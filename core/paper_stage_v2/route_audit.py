from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json

from .contracts import (
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_INPUT_SUMMARY_SCHEMA_VERSION,
    PAPER_STAGE_V2_ROUTE_AUDIT_SCHEMA_VERSION,
)
from .publish_gate import build_publish_bundle, materialize_publish_bundle


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or "").strip()
    return text if text else default


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _required_json(
    *,
    path: Path,
    label: str,
    expected_schema_version: str,
) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError("route_audit_missing_or_invalid_input:" + label)
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            "route_audit_schema_mismatch:"
            + label
            + ":"
            + (_as_text(payload.get("schema_version", "")) or "missing")
        )
    return payload


def _cleanup_output(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError:
        return


def cleanup_route_audit_outputs(*, paths: dict[str, Path]) -> None:
    for output_path in (
        Path(paths["route_audit_path"]),
        Path(paths["publish_bundle_path"]),
    ):
        _cleanup_output(output_path)
        if output_path.exists():
            raise RuntimeError("route_audit_cleanup_failed_stale_output:" + output_path.name)


def _publish_bundle_from_route_audit_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    payload = bundle.get("publish_bundle_payload")
    return payload if isinstance(payload, dict) else {}


def build_route_audit_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    publish_bundle_payload = build_publish_bundle(paths=paths)
    route_audit_path = Path(paths["route_audit_path"]).resolve()
    publish_bundle_path = Path(paths["publish_bundle_path"]).resolve()
    input_summary_path = Path(paths["input_summary_path"]).resolve()
    input_dependencies = list(publish_bundle_payload["input_dependencies"])
    if "stage_input_summary.json" not in input_dependencies:
        input_dependencies.append("stage_input_summary.json")
    visible_input_paths = list(publish_bundle_payload.get("visible_input_paths", []))
    if str(input_summary_path) not in visible_input_paths:
        visible_input_paths.append(str(input_summary_path))
    bundle_payload = {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "route_audit",
        "display_name": "route audit",
        "bundle_path": str(Path(paths["route_audit_bundle_path"]).resolve()),
        "status_file": str(Path(paths["subflows_path"]).resolve()),
        "implemented": True,
        "input_dependencies": input_dependencies,
        "expected_outputs": [
            "paper_stage_v2/audit/route_audit.json",
            "paper_stage_v2/bundles/publish_bundle.json",
        ],
        "visible_input_paths": visible_input_paths,
        "visible_output_paths": [str(route_audit_path), str(publish_bundle_path)],
        "route_audit_output_path": str(route_audit_path),
        "publish_bundle_output_path": str(publish_bundle_path),
        "publish_bundle_payload": publish_bundle_payload,
        "notes": [
            "Route audit freezes the review-blocked lineage into an explicit pre-publish audit artifact before publish_gate.",
            "It may materialize publish_bundle.json for the downstream gate, but it does not decide publication on its own.",
        ],
    }
    conditional_input_dependencies = list(
        publish_bundle_payload.get("conditional_input_dependencies", [])
    )
    if conditional_input_dependencies:
        bundle_payload["conditional_input_dependencies"] = conditional_input_dependencies
    return bundle_payload


def materialize_route_audit_bundle(*, paths: dict[str, Path]) -> dict[str, Any]:
    bundle_payload = build_route_audit_bundle(paths=paths)
    atomic_write_json(
        Path(paths["route_audit_bundle_path"]),
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    return bundle_payload


def _required_route_audit_bundle(path: Path) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError("route_audit_missing_or_invalid_bundle:" + path.name)
    if _as_text(payload.get("schema_version", "")) != PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION:
        raise RuntimeError(
            "route_audit_bundle_schema_mismatch:"
            + (_as_text(payload.get("schema_version", "")) or "missing")
        )
    if _as_text(payload.get("subflow_id", "")) != "route_audit":
        raise RuntimeError("route_audit_missing_or_invalid_bundle:" + path.name)
    return payload


def _first_publish_bundle_mismatch(
    frozen_payload: dict[str, Any],
    current_payload: dict[str, Any],
) -> str:
    keys: list[str] = []
    for source in (frozen_payload, current_payload):
        for key in source.keys():
            if key not in keys:
                keys.append(key)
    for key in keys:
        if frozen_payload.get(key) != current_payload.get(key):
            return str(key)
    return "payload"


def _string_list(value: Any) -> list[str]:
    normalized: list[str] = []
    for item in _as_list(value):
        text = _as_text(item)
        if text:
            normalized.append(text)
    return normalized


PUBLISH_READY_FINAL_OBJECTIVE_STATUSES = {
    "satisfied",
    "ready",
    "publish_ready",
    "completed",
}
PUBLISH_READY_NEXT_ACTIONS = {
    "proceed_to_paper_generation",
    "proceed_to_publication",
    "publish",
    "paper_ready",
}

def _objective_publish_readiness(*, paths: dict[str, Path]) -> dict[str, Any]:
    input_summary_payload = _required_json(
        path=Path(paths["input_summary_path"]),
        label="stage_input_summary",
        expected_schema_version=PAPER_STAGE_V2_INPUT_SUMMARY_SCHEMA_VERSION,
    )
    final_objective_status = _as_text(
        input_summary_payload.get("final_objective_status", "")
    ).lower()
    recommended_next_action = _as_text(
        input_summary_payload.get("recommended_next_action", "")
    ).lower()
    objective_publish_ready = True
    upstream_rework_sources: list[str] = []
    upstream_rework_reasons: list[str] = []
    stage_input_summary_reasons: list[str] = []

    if (
        final_objective_status
        and final_objective_status not in PUBLISH_READY_FINAL_OBJECTIVE_STATUSES
    ):
        objective_publish_ready = False
        stage_input_summary_reasons.append("final_objective_status:" + final_objective_status)
    if (
        recommended_next_action
        and recommended_next_action not in PUBLISH_READY_NEXT_ACTIONS
    ):
        objective_publish_ready = False
        stage_input_summary_reasons.append(
            "recommended_next_action:" + recommended_next_action
        )
    if stage_input_summary_reasons:
        upstream_rework_sources.append("stage_input_summary")
        upstream_rework_reasons.extend(stage_input_summary_reasons)

    return {
        "final_objective_status": final_objective_status,
        "recommended_next_action": recommended_next_action,
        "publish_ready": objective_publish_ready,
        "upstream_rework_sources": _string_list(upstream_rework_sources),
        "upstream_rework_reasons": _string_list(upstream_rework_reasons),
    }


def run_route_audit(*, paths: dict[str, Path]) -> dict[str, Any]:
    cleanup_route_audit_outputs(paths=paths)
    bundle = _required_route_audit_bundle(Path(paths["route_audit_bundle_path"]))
    frozen_publish_bundle_payload = _publish_bundle_from_route_audit_bundle(bundle)
    if not frozen_publish_bundle_payload:
        raise RuntimeError("route_audit_missing_or_invalid_bundle:publish_bundle_payload")

    current_publish_bundle_payload = build_publish_bundle(paths=paths)
    if frozen_publish_bundle_payload != current_publish_bundle_payload:
        raise RuntimeError(
            "route_audit_frozen_publish_bundle_mismatch:"
            + _first_publish_bundle_mismatch(
                frozen_publish_bundle_payload,
                current_publish_bundle_payload,
            )
        )

    record_path = Path(frozen_publish_bundle_payload["review_blocked_patch_record_path"])
    record_payload = _read_json(record_path)
    contract_path_text = _as_text(
        frozen_publish_bundle_payload.get("review_blocked_patch_contract_path", ""),
        default="",
    )
    page_budget_payload = _read_json(
        Path(frozen_publish_bundle_payload["page_budget_record_path"])
    )
    objective_publish_readiness = _objective_publish_readiness(paths=paths)
    review_verdict = _as_text(record_payload.get("review_verdict", ""))
    patch_required = bool(record_payload.get("patch_required", False))
    issue_count = int(record_payload.get("issue_count", 0) or 0)
    blocking_issue_count = int(record_payload.get("blocking_issue_count", 0) or 0)
    contract_active = bool(contract_path_text)
    final_objective_status = _as_text(
        objective_publish_readiness.get("final_objective_status", "")
    ).lower()
    recommended_next_action = _as_text(
        objective_publish_readiness.get("recommended_next_action", "")
    ).lower()
    objective_publish_ready = bool(
        objective_publish_readiness.get("publish_ready", True)
    )
    publish_candidate = (
        review_verdict == "pass"
        and not patch_required
        and blocking_issue_count == 0
        and not contract_active
    )
    if not objective_publish_ready:
        publish_gate_decision_hint = "upstream_rework_required"
        publish_gate_reason_hint = "upstream_rework_required"
        repair_recommendation = "escalate_to_upstream_rework"
        publish_gate_outcome_hint = "upstream_rework_required"
    elif publish_candidate:
        publish_gate_decision_hint = "published"
        publish_gate_reason_hint = "published"
        repair_recommendation = "none"
        publish_gate_outcome_hint = "candidate_for_publish_gate"
    else:
        publish_gate_decision_hint = "publish_blocked"
        publish_gate_reason_hint = "publish_blocked_by_review"
        repair_recommendation = "apply_review_blocked_patch_contract"
        publish_gate_outcome_hint = "repair_required_before_publish_gate"

    route_audit_payload = {
        "schema_version": PAPER_STAGE_V2_ROUTE_AUDIT_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "status": "completed",
        "route_audit_status": "completed",
        "route_audit_bundle_path": str(Path(paths["route_audit_bundle_path"]).resolve()),
        "route_audit_path": str(Path(paths["route_audit_path"]).resolve()),
        "publish_bundle_path": str(Path(paths["publish_bundle_path"]).resolve()),
        "publish_gate_output_path": str(
            frozen_publish_bundle_payload.get("publish_gate_output_path", "") or ""
        ),
        "review_blocked_patch_record_path": str(record_path.resolve()),
        "review_blocked_patch_contract_path": contract_path_text,
        "input_dependencies": _string_list(bundle.get("input_dependencies", [])),
        "conditional_input_dependencies": _string_list(
            frozen_publish_bundle_payload.get("conditional_input_dependencies", [])
        ),
        "visible_input_paths": _string_list(bundle.get("visible_input_paths", [])),
        "visible_output_paths": [
            str(Path(paths["route_audit_path"]).resolve()),
            str(Path(paths["publish_bundle_path"]).resolve()),
        ],
        "review_verdict": review_verdict,
        "patch_required": patch_required,
        "issue_count": issue_count,
        "blocking_issue_count": blocking_issue_count,
        "objective_summary": {
            "final_objective_status": final_objective_status,
            "recommended_next_action": recommended_next_action,
            "publish_ready": objective_publish_ready,
            "upstream_rework_sources": _string_list(
                objective_publish_readiness.get("upstream_rework_sources", [])
            ),
            "upstream_rework_reasons": _string_list(
                objective_publish_readiness.get("upstream_rework_reasons", [])
            ),
        },
        "publish_gate_decision_hint": publish_gate_decision_hint,
        "publish_gate_reason_hint": publish_gate_reason_hint,
        "submission_readiness_matrix": {
            "review_verdict": review_verdict,
            "patch_required": patch_required,
            "issue_count": issue_count,
            "blocking_issue_count": blocking_issue_count,
            "contract_active": contract_active,
            "objective_publish_ready": objective_publish_ready,
            "publish_gate_outcome_hint": publish_gate_outcome_hint,
        },
        "repair_recommendation": repair_recommendation,
        "recommended_next_subflow": "gate_results_publish_status",
        "active_version_lineage_summary": {
            "review_blocked_patch_record_sha256": str(
                frozen_publish_bundle_payload.get("review_blocked_patch_record_sha256", "")
                or ""
            ),
            "review_blocked_patch_contract_sha256": str(
                frozen_publish_bundle_payload.get("review_blocked_patch_contract_sha256", "")
                or ""
            ),
            "pdf_review_bundle_sha256": str(
                frozen_publish_bundle_payload.get("pdf_review_bundle_sha256", "") or ""
            ),
            "review_verdict_sha256": str(
                frozen_publish_bundle_payload.get("review_verdict_sha256", "") or ""
            ),
            "review_issue_packet_sha256": str(
                frozen_publish_bundle_payload.get("review_issue_packet_sha256", "") or ""
            ),
            "compile_record_sha256": str(
                frozen_publish_bundle_payload.get("compile_record_sha256", "") or ""
            ),
            "page_budget_record_sha256": str(
                frozen_publish_bundle_payload.get("page_budget_record_sha256", "") or ""
            ),
            "reviewed_paper_sha256": str(
                frozen_publish_bundle_payload.get("reviewed_paper_sha256", "") or ""
            ),
            "reviewed_pdf_sha256": str(
                frozen_publish_bundle_payload.get("reviewed_pdf_sha256", "") or ""
            ),
        },
        "rollback_history": [
            {
                "source": "review_blocked_patch_contract",
                "active": contract_active,
                "path": contract_path_text,
            }
        ],
        "budget_consumption_summary": {
            "page_budget_status": _as_text(page_budget_payload.get("page_budget_status", "")),
            "blocked_reason": _as_text(page_budget_payload.get("blocked_reason", "")),
            "main_text_page_target": int(
                page_budget_payload.get("main_text_page_target", 0) or 0
            ),
            "actual_main_page_count": int(
                page_budget_payload.get("actual_main_page_count", 0) or 0
            ),
            "page_budget_record_path": str(
                frozen_publish_bundle_payload.get("page_budget_record_path", "") or ""
            ),
            "page_budget_record_sha256": str(
                frozen_publish_bundle_payload.get("page_budget_record_sha256", "") or ""
            ),
        },
        "notes": [
            "Route audit consumed only the frozen review-blocked patch lineage, stage input summary, and page-budget evidence before publish_gate.",
            "It materialized a standalone audit artifact plus the downstream publish bundle without making the final publish decision.",
        ],
    }
    atomic_write_json(
        Path(paths["route_audit_path"]),
        route_audit_payload,
        ensure_ascii=False,
        indent=2,
    )
    materialize_publish_bundle(paths=paths)
    return {
        "route_audit_status": "completed",
        "route_audit_path": str(Path(paths["route_audit_path"]).resolve()),
        "publish_bundle_path": str(Path(paths["publish_bundle_path"]).resolve()),
        "review_verdict": review_verdict,
        "patch_required": patch_required,
        "issue_count": issue_count,
        "blocking_issue_count": blocking_issue_count,
        "output_files": [
            str(Path(paths["route_audit_path"]).resolve()),
            str(Path(paths["publish_bundle_path"]).resolve()),
        ],
        "completion_contract_satisfied": Path(paths["route_audit_path"]).exists()
        and Path(paths["publish_bundle_path"]).exists(),
    }
