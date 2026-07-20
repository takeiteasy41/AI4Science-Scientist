from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json, atomic_write_text
from core.settings import PaperConfig

from .contracts import (
    A_BLOCK_CANONICAL_REPLACEMENT_FIELDS,
    A_BLOCK_FINAL_LANDING_POLICY,
    BUSINESS_SUBFLOW_SPECS,
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_MANIFEST_SCHEMA_VERSION,
    PAPER_STAGE_V2_REASON_FAIL_CLOSED,
    PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY,
    PAPER_STAGE_V2_WRITEUP_INPUTS_MANIFEST_SCHEMA_VERSION,
    build_a_block_compatibility_consumer_audit,
)
from .content_review import (
    cleanup_content_review_outputs,
    run_content_review_full,
    run_content_review_patch_loop,
)
from .compile import (
    cleanup_compile_outputs,
    materialize_compile_bundle,
    run_writeup_compile,
)
from .page_budget import (
    cleanup_page_budget_outputs,
    materialize_page_budget_bundle,
    run_page_budget_adjustment_loop,
)
from .light_content_review import (
    cleanup_light_content_review_outputs,
    materialize_light_content_review_bundle,
    run_light_content_review,
)
from .artifact_planning import (
    run_artifact_preparation,
)
from .citation_planning import (
    cleanup_citation_planning_outputs,
    run_citation_planning,
)
from .citation_verification import (
    cleanup_citation_verification_outputs,
    run_citation_verification_rebalance,
)
from .codex_draft import (
    materialize_writer_normalization_bundle,
    run_codex_planner,
    run_codex_writer_draft,
    run_writer_normalization_hydration,
)
from .evidence_packaging import build_evidence_packaging_payloads
from .governance import build_governance_freeze_payloads
from .input_builder import (
    build_stage_input_snapshot,
    build_stage_input_summary,
    normalize_paper_stage_v2_request,
)
from .paths import REPO_ROOT, build_paper_stage_v2_paths
from .pdf_review import (
    cleanup_pdf_review_outputs,
    materialize_pdf_review_bundle,
    run_pdf_review,
)
from .route_audit import (
    cleanup_route_audit_outputs,
    materialize_route_audit_bundle,
    run_route_audit,
)
from .publish_gate import (
    cleanup_publish_gate_outputs,
    run_publish_gate,
)
from .promote import cleanup_promote_outputs, run_promote
from .review_blocked_patch import (
    cleanup_review_blocked_patch_outputs,
    materialize_and_run_review_blocked_patch_loop,
    run_page_budget_blocked_page_fit_loop,
)
from .render_capture import (
    cleanup_render_capture_outputs,
    materialize_render_capture_bundle,
    run_render_capture,
)
from .status import (
    build_audit_payload,
    build_initial_subflow_states,
    build_io_contract,
    build_placeholder_bundle_payload,
    build_status_payload,
    canonical_subflow_states_for_persistence,
    update_subflow_state,
    utc_now_iso,
)
from .writeup_inputs import build_writeup_inputs_materialization_payloads


class _RenderCaptureStageError(RuntimeError):
    pass


class _PageBudgetStageError(RuntimeError):
    pass


class _LightContentReviewStageError(RuntimeError):
    pass


class _PdfReviewStageError(RuntimeError):
    pass


class _ReviewBlockedPatchStageError(RuntimeError):
    pass


class _RouteAuditStageError(RuntimeError):
    pass


class _PublishGateStageError(RuntimeError):
    pass


class _CodexPlannerStageBlocked(RuntimeError):
    pass


class _CitationPlanningStageError(RuntimeError):
    pass


class _CodexWriterStageError(RuntimeError):
    pass


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_json(path: Path, payload: Any) -> str:
    return atomic_write_json(path, payload, ensure_ascii=False, indent=2)


def _cleanup_governance_outputs(*, paths: dict[str, Path]) -> None:
    for key in (
        "submission_readiness_contract_path",
        "reference_exemplar_profile_path",
        "paper_stage_policy_path",
        "venue_profile_path",
        "governance_bundle_path",
    ):
        target = Path(paths[key])
        if target.exists():
            target.unlink()


def _cleanup_evidence_packaging_outputs(*, paths: dict[str, Path]) -> None:
    for key in (
        "paper_package_manifest_path",
        "paper_package_registry_path",
        "paper_package_claim_graph_path",
        "claim_graph_path",
        "implementation_formula_inventory_path",
        "evidence_packaging_bundle_path",
    ):
        target = Path(paths[key])
        if target.exists():
            target.unlink()


def _cleanup_publish_gate_after_failure(*, paths: dict[str, Path]) -> str:
    try:
        cleanup_publish_gate_outputs(paths=paths)
    except Exception as exc:
        return (
            " | publish_gate_terminal_artifact_cleanup_failed: "
            + str(exc).strip()
        )
    return ""


def _cleanup_pdf_review_after_failure(*, paths: dict[str, Path]) -> str:
    try:
        cleanup_pdf_review_outputs(paths=paths)
    except Exception as exc:
        return (
            " | pdf_review_terminal_artifact_cleanup_failed: "
            + str(exc).strip()
        )
    return ""


def _cleanup_route_audit_after_failure(*, paths: dict[str, Path]) -> str:
    try:
        cleanup_route_audit_outputs(paths=paths)
    except Exception as exc:
        return (
            " | route_audit_terminal_artifact_cleanup_failed: "
            + str(exc).strip()
        )
    return ""


def _cleanup_compile_after_failure(*, paths: dict[str, Path]) -> str:
    try:
        cleanup_compile_outputs(paths=paths)
    except Exception as exc:
        return (
            " | writeup_compile_terminal_artifact_cleanup_failed: "
            + str(exc).strip()
        )
    return ""


def _remove_output_if_present(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError:
        return


def _cleanup_terminal_persistence_outputs_after_failure(
    *, paths: dict[str, Path]
) -> str:
    error_text = _cleanup_publish_gate_after_failure(paths=paths)
    for label, key in (
        ("subflows", "subflows_path"),
        ("status", "status_path"),
        ("audit", "audit_path"),
        ("manifest", "manifest_path"),
    ):
        output_path = Path(paths[key])
        try:
            _remove_output_if_present(output_path)
            if output_path.exists():
                raise RuntimeError(output_path.name)
        except Exception as exc:
            error_text += (
                f" | final_{label}_artifact_cleanup_failed: {str(exc).strip()}"
            )
    return error_text


def _subflows_payload(subflow_states: list[dict[str, Any]]) -> dict[str, Any]:
    persisted_subflows = canonical_subflow_states_for_persistence(subflow_states)
    return {
        "schema_version": "paper_stage_v2_subflows_v1",
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflows": persisted_subflows,
        "ledger_scope": "canonical_external_subflows",
        "compatibility_policy": {
            "legacy_a_block_rows_persisted": False,
            "legacy_a_block_rows_available_in_status_audit": True,
            "a_block_done_status_name": A_BLOCK_FINAL_LANDING_POLICY["status_name"],
            "open_ended_next_optimization_recommendations_allowed": (
                A_BLOCK_FINAL_LANDING_POLICY["completion_gate"][
                    "open_ended_next_optimization_recommendations_allowed"
                ]
            ),
            "generic_next_step_advice_allowed": (
                A_BLOCK_FINAL_LANDING_POLICY[
                    "non_actionable_recommendation_policy"
                ]["generic_next_step_advice_allowed"]
            ),
            "current_explicit_next_step_when_a_block_done": (
                A_BLOCK_FINAL_LANDING_POLICY["terminal_stop_condition"][
                    "current_explicit_next_step_when_satisfied"
                ]
            ),
            "followup_required_when_a_block_done": (
                A_BLOCK_FINAL_LANDING_POLICY["terminal_stop_condition"][
                    "followup_required_when_satisfied"
                ]
            ),
            "non_actionable_followup_suppressed_when_a_block_done": True,
            "allowed_followup_sources": list(
                A_BLOCK_FINAL_LANDING_POLICY["allowed_followup_sources"]
            ),
            "terminal_response_policy": A_BLOCK_FINAL_LANDING_POLICY[
                "terminal_response_policy"
            ],
            "forbidden_report_items": list(
                A_BLOCK_FINAL_LANDING_POLICY["terminal_stop_condition"][
                    "forbidden_report_items"
                ]
            ),
            "removal_condition": (
                "Remove legacy A-block status mirror construction after downstream "
                "callers consume artifact_preparation and writeup_input_materialization "
                "directly."
            ),
        },
    }


def _update_legacy_a_block_compatibility_state(
    subflow_states: list[dict[str, Any]],
    *,
    paths: dict[str, Path],
    subflow_id: str,
    status: str,
    inputs_ready: bool,
    outputs_present: bool,
    implemented: bool,
    notes: list[str],
    output_files: list[str],
    started_at: str,
    finished_at: str,
    canonical_owner_subflow_id: str,
    canonical_owner_output_key: str = "",
    compatibility_output_key: str = "",
) -> list[dict[str, Any]]:
    extra_fields = {
        "compatibility_mirror_of": canonical_owner_subflow_id,
        "canonical_owner_subflow_id": canonical_owner_subflow_id,
        "compatibility_status": "temporary_legacy_a_block_status_row",
    }
    if canonical_owner_output_key:
        extra_fields["canonical_owner_output_key"] = canonical_owner_output_key
    if compatibility_output_key:
        extra_fields["compatibility_output_key"] = compatibility_output_key
    return update_subflow_state(
        subflow_states,
        subflow_id=subflow_id,
        status=status,
        inputs_ready=inputs_ready,
        outputs_present=outputs_present,
        implemented=implemented,
        notes=notes,
        output_files=output_files,
        started_at=started_at,
        finished_at=finished_at,
        extra_fields=extra_fields,
        paths=paths,
    )


def _persist_terminal_outputs(
    *,
    paths: dict[str, Path],
    subflow_states: list[dict[str, Any]],
    request_payload: dict[str, Any],
    status_payload: dict[str, Any],
    audit_payload: dict[str, Any],
    reason: str,
    success: bool,
    published: bool,
    content_review_patch_contract_path: str = "",
    review_blocked_patch_record_path: str = "",
    review_blocked_patch_contract_path: str = "",
    route_audit_path: str = "",
    route_audit_status: str = "",
    publish_bundle_path: str = "",
    publish_gate_path: str = "",
    gate_decision: str = "",
    publish_blocked_reason: str = "",
    publish_blocking_issue_count: int = 0,
) -> str:
    errors: list[str] = []
    try:
        _write_json(paths["subflows_path"], _subflows_payload(subflow_states))
    except Exception as exc:
        errors.append("final_subflows_persist_failed: " + str(exc).strip())
    try:
        _write_json(paths["status_path"], status_payload)
    except Exception as exc:
        errors.append("final_status_persist_failed: " + str(exc).strip())
    try:
        _write_json(paths["audit_path"], audit_payload)
    except Exception as exc:
        errors.append("final_audit_persist_failed: " + str(exc).strip())
    try:
        if str(reason or "").startswith(PAPER_STAGE_V2_REASON_FAIL_CLOSED):
            _write_fail_closed_manifest(
                paths=paths,
                request_payload=request_payload,
                status_payload=status_payload,
                reason=reason,
                content_review_patch_contract_path=content_review_patch_contract_path,
                review_blocked_patch_record_path=review_blocked_patch_record_path,
                review_blocked_patch_contract_path=review_blocked_patch_contract_path,
                route_audit_path=route_audit_path,
                route_audit_status=route_audit_status,
                publish_bundle_path=publish_bundle_path,
                publish_gate_path=publish_gate_path,
                gate_decision=gate_decision,
                publish_blocked_reason=publish_blocked_reason,
                publish_blocking_issue_count=publish_blocking_issue_count,
            )
        elif str(publish_gate_path or "").strip():
            _write_final_gate_manifest(
                paths=paths,
                request_payload=request_payload,
                status_payload=status_payload,
                reason=reason,
                success=success,
                published=published,
                content_review_patch_contract_path=content_review_patch_contract_path,
                review_blocked_patch_record_path=review_blocked_patch_record_path,
                review_blocked_patch_contract_path=review_blocked_patch_contract_path,
                route_audit_path=route_audit_path,
                route_audit_status=route_audit_status,
                publish_bundle_path=publish_bundle_path,
                publish_gate_path=publish_gate_path,
                gate_decision=gate_decision,
                publish_blocked_reason=publish_blocked_reason,
                publish_blocking_issue_count=publish_blocking_issue_count,
            )
    except Exception as exc:
        errors.append("final_manifest_persist_failed: " + str(exc).strip())
    return " | ".join(error for error in errors if str(error).strip())


def _write_placeholder_paper(path: Path) -> str:
    return atomic_write_text(
        path,
        "\n".join(
            [
                "# Paper Stage V2 Scaffold",
                "",
                "This is a scaffold-only placeholder document.",
                "This placeholder is replaced as V2 subflows materialize canonical paper outputs.",
                "",
            ]
        ),
        encoding="utf-8",
    )


def _manifest_payload(
    *,
    paths: dict[str, Path],
    request_payload: dict[str, Any],
) -> dict[str, Any]:
    existing_manifest: dict[str, Any] = {}
    try:
        if paths["manifest_path"].exists():
            loaded_manifest = json.loads(paths["manifest_path"].read_text(encoding="utf-8"))
            if isinstance(loaded_manifest, dict):
                existing_manifest = loaded_manifest
    except Exception:
        existing_manifest = {}
    compatibility_bundle_keys = {
        "artifact_planning_bundle_path",
        "plot_bundle_path",
        "hash_refresh_bundle_path",
    }
    bundle_keys: list[str] = []
    bundle_keys.append("artifact_preparation_bundle_path")
    for spec in BUSINESS_SUBFLOW_SPECS:
        bundle_key = str(spec.get("bundle_key", "") or "").strip()
        if bundle_key and bundle_key not in bundle_keys:
            bundle_keys.append(bundle_key)
        for auxiliary_key in spec.get("auxiliary_bundle_keys", []):
            normalized_key = str(auxiliary_key or "").strip()
            if normalized_key and normalized_key not in bundle_keys:
                bundle_keys.append(normalized_key)
    bundle_paths = {
        key: str(paths[key])
        for key in bundle_keys
        if key in paths and key not in compatibility_bundle_keys
    }
    compatibility_bundle_paths = {
        key: str(paths[key])
        for key in compatibility_bundle_keys
        if key in paths
    }
    (
        _a_block_canonical_paths,
        _a_block_compatibility_paths,
        _a_block_compatibility_policy,
        a_block_dependency_audit,
    ) = _a_block_stage_io_policy(paths=paths)
    compatibility_removal_candidates = list(
        a_block_dependency_audit.get("compatibility_removal_candidates", [])
    )
    compatibility_removal_blockers = list(
        a_block_dependency_audit.get("active_compatibility_removal_blockers", [])
    )
    payload = {
        "schema_version": PAPER_STAGE_V2_MANIFEST_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "experiment_id": str(request_payload.get("experiment_id", "") or ""),
        "project_dir": str(paths["project_dir"]),
        "paper_path": str(paths["paper_path"]),
        "pdf_path": str(paths["pdf_path"]) if paths["pdf_path"].exists() else "",
        "status_path": str(paths["status_path"]),
        "io_contract_path": str(paths["io_contract_path"]),
        "paper_package_outputs": {
            "paper_package_manifest_path": str(paths["paper_package_manifest_path"]),
            "paper_package_registry_path": str(paths["paper_package_registry_path"]),
            "paper_package_claim_graph_path": str(
                paths["paper_package_claim_graph_path"]
            ),
            "implementation_formula_inventory_path": str(
                paths["implementation_formula_inventory_path"]
            ),
        },
        "a_block_canonical_summary": {
            "status_name": A_BLOCK_FINAL_LANDING_POLICY["status_name"],
            "external_subflow_order": list(
                A_BLOCK_FINAL_LANDING_POLICY["external_subflow_order"]
            ),
            "canonical_manifest_fields": [
                "paper_package_outputs",
                "artifact_preparation_outputs",
                "writeup_input_materialization_freeze",
            ],
            "legacy_compatibility_fields": [
                "artifact_planning_outputs",
                "plotting_outputs",
                "hash_refresh_outputs",
            ],
            "compatibility_bundle_keys": sorted(compatibility_bundle_paths),
            "legacy_fields_are_canonical": False,
            "current_explicit_next_step_when_done": A_BLOCK_FINAL_LANDING_POLICY[
                "terminal_stop_condition"
            ]["current_explicit_next_step_when_satisfied"],
            "followup_required_when_done": A_BLOCK_FINAL_LANDING_POLICY[
                "terminal_stop_condition"
            ]["followup_required_when_satisfied"],
            "compatibility_removal_audit_source": "a_block_legacy_dependency_audit",
            "compatibility_dependency_audit_status": str(
                a_block_dependency_audit.get("status", "") or ""
            ),
            "compatibility_consumer_audit_status": str(
                a_block_dependency_audit.get("consumer_audit_status", "") or ""
            ),
            "compatibility_removal_candidate_count": len(
                compatibility_removal_candidates
            ),
            "compatibility_removal_candidates": compatibility_removal_candidates,
            "compatibility_removal_blocker_count": len(
                compatibility_removal_blockers
            ),
            "compatibility_removal_blockers": compatibility_removal_blockers,
            "canonical_replacement_fields": dict(
                a_block_dependency_audit.get("canonical_replacement_fields", {})
            ),
            "allowed_followup_sources": list(
                A_BLOCK_FINAL_LANDING_POLICY["allowed_followup_sources"]
            ),
        },
        "artifact_preparation_outputs": {
            "artifact_plan_path": str(paths["artifact_plan_path"]),
            "paper_figure_data_path": str(paths["paper_figure_data_path"]),
            "figure_manifest_path": str(paths["figure_manifest_path"]),
            "figure_review_path": str(paths["figure_review_path"]),
            "artifact_visual_qa_path": str(paths["artifact_visual_qa_path"]),
            "figure_cards_manifest_path": str(paths["figure_cards_manifest_path"]),
            "artifact_preparation_bundle_path": str(
                paths["artifact_preparation_bundle_path"]
            ),
        },
        "compatibility_artifact_planning_outputs": {
            "field_role": "compatibility_pointer",
            "canonical_manifest_field": "artifact_preparation_outputs",
            "canonical_owner_subflow_id": "artifact_preparation",
            "canonical_owner_output_key": "artifact_plan",
            "compatibility_status": "temporary_legacy_artifact_plan_pointer",
            "removal_condition": (
                "Remove after downstream callers consume artifact_preparation_outputs "
                "and artifact_preparation_bundle.json directly."
            ),
            "paper_package_artifact_plan_path": str(
                paths["paper_package_artifact_plan_path"]
            ),
            "artifact_plan_path": str(paths["artifact_plan_path"]),
        },
        "artifact_planning_outputs": {
            "field_role": "compatibility_pointer",
            "canonical_manifest_field": "artifact_preparation_outputs",
            "canonical_owner_subflow_id": "artifact_preparation",
            "canonical_owner_output_key": "artifact_plan",
            "compatibility_status": "temporary_legacy_artifact_plan_pointer",
            "removal_condition": (
                "Remove after downstream callers consume artifact_preparation_outputs "
                "and artifact_preparation_bundle.json directly."
            ),
            "paper_package_artifact_plan_path": str(
                paths["paper_package_artifact_plan_path"]
            ),
            "artifact_plan_path": str(paths["artifact_plan_path"]),
        },
        "compatibility_legacy_alias_outputs": {
            "field_role": "compatibility_pointer",
            "canonical_manifest_field": "paper_package_outputs",
            "canonical_owner_subflow_id": "evidence_packaging",
            "canonical_owner_output_key": "paper_package_claim_graph_path",
            "compatibility_status": "temporary_legacy_claim_graph_pointer",
            "removal_condition": (
                "Remove after downstream callers consume paper_package_outputs "
                "directly and no longer require claim_graph_path as a legacy alias."
            ),
            "claim_graph_path": str(paths["claim_graph_path"]),
        },
        "legacy_alias_outputs": {
            "field_role": "compatibility_pointer",
            "canonical_manifest_field": "paper_package_outputs",
            "canonical_owner_subflow_id": "evidence_packaging",
            "canonical_owner_output_key": "paper_package_claim_graph_path",
            "compatibility_status": "temporary_legacy_claim_graph_pointer",
            "removal_condition": (
                "Remove after downstream callers consume paper_package_outputs "
                "directly and no longer require claim_graph_path as a legacy alias."
            ),
            "claim_graph_path": str(paths["claim_graph_path"]),
        },
        "compatibility_plotting_outputs": {
            "field_role": "compatibility_pointer",
            "canonical_manifest_field": "artifact_preparation_outputs",
            "canonical_owner_subflow_id": "artifact_preparation",
            "canonical_owner_output_key": "canonical_boundary_outputs",
            "compatibility_status": "temporary_legacy_plotting_pointer",
            "removal_condition": (
                "Remove after downstream callers consume artifact_preparation_outputs "
                "for visual artifacts and figure cards."
            ),
            "paper_figure_data_path": str(paths["paper_figure_data_path"]),
            "figure_manifest_path": str(paths["figure_manifest_path"]),
            "figure_review_path": str(paths["figure_review_path"]),
            "artifact_visual_qa_path": str(paths["artifact_visual_qa_path"]),
            "figure_cards_manifest_path": str(paths["figure_cards_manifest_path"]),
        },
        "plotting_outputs": {
            "field_role": "compatibility_pointer",
            "canonical_manifest_field": "artifact_preparation_outputs",
            "canonical_owner_subflow_id": "artifact_preparation",
            "canonical_owner_output_key": "canonical_boundary_outputs",
            "compatibility_status": "temporary_legacy_plotting_pointer",
            "removal_condition": (
                "Remove after downstream callers consume artifact_preparation_outputs "
                "for visual artifacts and figure cards."
            ),
            "paper_figure_data_path": str(paths["paper_figure_data_path"]),
            "figure_manifest_path": str(paths["figure_manifest_path"]),
            "figure_review_path": str(paths["figure_review_path"]),
            "artifact_visual_qa_path": str(paths["artifact_visual_qa_path"]),
            "figure_cards_manifest_path": str(paths["figure_cards_manifest_path"]),
        },
        "bundle_paths": bundle_paths,
        "compatibility_bundle_paths": compatibility_bundle_paths,
        "compatibility_bundle_policy": {
            "status": "temporary_transition_aid",
            "canonical_manifest_fields": [
                "artifact_preparation_outputs",
                "writeup_input_materialization_freeze",
            ],
            "compatibility_bundle_keys": sorted(compatibility_bundle_paths),
            "removal_condition": (
                "Remove after downstream callers consume canonical bundle_paths, "
                "artifact_preparation_outputs, and writeup_input_materialization "
                "freeze metadata without reading legacy A-block bundles."
            ),
        },
        "compatibility_hash_refresh_outputs": {
            "field_role": "compatibility_pointer",
            "canonical_manifest_field": "writeup_input_materialization_freeze",
            "hash_refresh_bundle_path": str(paths["hash_refresh_bundle_path"]),
            "approved_artifact_count": 0,
            "freeze_sha256": "",
            "canonical_owner_subflow_id": "writeup_input_materialization",
            "canonical_owner_output_key": "freeze_metadata",
            "compatibility_status": "temporary_hash_refresh_manifest_pointer",
            "removal_condition": (
                "Remove after downstream callers consume writeup_input_materialization "
                "freeze metadata directly."
            ),
        },
        "notes": [
            "Scaffold-only manifest for the paper stage V2 bootstrap round.",
        ],
    }
    existing_hash_refresh_outputs = existing_manifest.get("hash_refresh_outputs")
    if isinstance(existing_hash_refresh_outputs, dict):
        payload["compatibility_hash_refresh_outputs"] = dict(existing_hash_refresh_outputs)
        payload["hash_refresh_outputs"] = dict(existing_hash_refresh_outputs)
    elif "hash_refresh_outputs" not in payload:
        payload["hash_refresh_outputs"] = dict(payload["compatibility_hash_refresh_outputs"])
    return payload


def _promote_outputs_payload(
    *,
    paths: dict[str, Path],
    promote_status: str = "",
    blocked_reason: str = "",
    promote_record_path: str = "",
) -> dict[str, Any]:
    normalized_promote_status = str(promote_status or "").strip()
    normalized_blocked_reason = (
        str(blocked_reason or "").strip()
        if normalized_promote_status == "blocked"
        else ""
    )
    normalized_promote_record_path = (
        str(promote_record_path or "").strip()
        if normalized_promote_status == "completed"
        else ""
    )
    if (
        not normalized_promote_record_path
        and normalized_promote_status == "completed"
        and paths["promote_record_path"].exists()
    ):
        normalized_promote_record_path = str(paths["promote_record_path"])
    return {
        "promote_bundle_path": str(paths["promote_bundle_path"]),
        "promote_status": normalized_promote_status,
        "blocked_reason": normalized_blocked_reason,
        "promote_record_path": normalized_promote_record_path,
        "citation_verification_verdict_path": str(
            paths["citation_verification_verdict_path"]
        )
        if paths["citation_verification_verdict_path"].exists()
        else "",
        "source_draft_path": str(paths["paper_codex_v2_path"])
        if paths["paper_codex_v2_path"].exists()
        else "",
        "source_grounding_path": str(paths["paper_codex_v2_grounding_path"])
        if paths["paper_codex_v2_grounding_path"].exists()
        else "",
        "source_normalization_record_path": str(paths["writer_normalization_record_path"])
        if paths["writer_normalization_record_path"].exists()
        else "",
        "target_paper_path": str(paths["paper_path"]),
    }


def _json_payload_sha256(payload: Any) -> str:
    import hashlib

    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _file_sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json_object(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _apply_page_fit_revalidated_subflows(
    *,
    subflow_states: list[dict[str, Any]],
    materialized_output_files_by_subflow: dict[str, list[str]],
    revalidated_subflows: Any,
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    if not isinstance(revalidated_subflows, dict):
        return subflow_states, materialized_output_files_by_subflow
    for subflow_id, raw_row in revalidated_subflows.items():
        if not isinstance(raw_row, dict):
            continue
        output_files = [
            str(item)
            for item in raw_row.get("output_files", [])
            if str(item or "").strip()
        ]
        subflow_states = update_subflow_state(
            subflow_states,
            subflow_id=str(subflow_id),
            status=str(raw_row.get("status", "completed") or "completed"),
            inputs_ready=bool(raw_row.get("inputs_ready", True)),
            outputs_present=bool(raw_row.get("outputs_present", bool(output_files))),
            implemented=True,
            notes=[
                str(item)
                for item in raw_row.get(
                    "notes",
                    ["Revalidated by the whole-paper page-fit transaction."],
                )
                if str(item or "").strip()
            ],
            output_files=output_files,
            started_at=str(raw_row.get("started_at", "") or utc_now_iso()),
            finished_at=str(raw_row.get("finished_at", "") or utc_now_iso()),
        )
        materialized_output_files_by_subflow[str(subflow_id)] = output_files
    return subflow_states, materialized_output_files_by_subflow


def _apply_committed_review_blocked_patch_payload(
    *,
    subflow_states: list[dict[str, Any]],
    materialized_output_files_by_subflow: dict[str, list[str]],
    payload: dict[str, Any],
    started_at: str,
    notes: list[str],
) -> tuple[
    list[dict[str, Any]],
    dict[str, list[str]],
    str,
    str,
]:
    record_path = str(payload.get("review_blocked_patch_record_path", "") or "")
    if not record_path:
        raise RuntimeError("review_blocked_patch_loop missing record path")
    contract_path = str(
        payload.get("review_blocked_patch_contract_path", "") or ""
    )
    output_files = [
        str(path)
        for path in payload.get("output_files", [])
        if str(path or "").strip()
    ]
    if record_path not in output_files:
        raise RuntimeError("review_blocked_patch_loop missing record output")

    subflow_states = update_subflow_state(
        subflow_states,
        subflow_id="review_blocked_patch_loop",
        status="completed",
        inputs_ready=True,
        outputs_present=True,
        implemented=True,
        notes=notes,
        output_files=output_files,
        started_at=started_at,
        finished_at=utc_now_iso(),
    )
    materialized_output_files_by_subflow["review_blocked_patch_loop"] = output_files
    return (
        subflow_states,
        materialized_output_files_by_subflow,
        record_path,
        contract_path,
    )


def _refresh_page_fit_manifest_sections(
    *,
    manifest_payload: dict[str, Any],
    paths: dict[str, Path],
) -> None:
    compile_record_path = Path(paths["compile_record_path"])
    compile_record = _read_json_object(compile_record_path)
    if compile_record:
        manifest_payload["compile_outputs"] = {
            "compile_bundle_path": str(paths["compile_bundle_path"]),
            "compile_record_path": str(compile_record_path),
            "compile_record_sha256": _file_sha256(compile_record_path),
            "pdf_path": str(paths["pdf_path"]),
            "pdf_sha256": str(compile_record.get("pdf_output_sha256", "") or ""),
            "paper_tex_path": str(paths["paper_tex_path"])
            if Path(paths["paper_tex_path"]).exists()
            else "",
            "completed_at": str(compile_record.get("completed_at", "") or ""),
        }

    page_budget_record_path = Path(paths["page_budget_record_path"])
    page_budget_record = _read_json_object(page_budget_record_path)
    if page_budget_record:
        manifest_payload["page_budget_outputs"] = {
            "page_budget_bundle_path": str(paths["page_budget_bundle_path"]),
            "page_budget_record_path": str(page_budget_record_path),
            "page_budget_record_sha256": _file_sha256(page_budget_record_path),
            "page_budget_status": str(
                page_budget_record.get("page_budget_status", "") or ""
            ),
            "blocked_reason": str(page_budget_record.get("blocked_reason", "") or ""),
            "actual_main_page_count": int(
                page_budget_record.get("actual_main_page_count", 0) or 0
            ),
            "main_text_page_target": int(
                page_budget_record.get("main_text_page_target", 0) or 0
            ),
            "round_count": int(page_budget_record.get("round_count", 0) or 0),
            "content_revision_round_count": int(
                page_budget_record.get("content_revision_round_count", 0) or 0
            ),
        }

    light_verdict = _read_json_object(Path(paths["light_content_review_verdict_path"]))
    if light_verdict:
        manifest_payload["light_content_review_outputs"] = {
            "light_content_review_bundle_path": str(
                paths["light_content_review_bundle_path"]
            ),
            "light_content_review_verdict_path": str(
                paths["light_content_review_verdict_path"]
            ),
            "light_content_review_issue_packet_path": str(
                paths["light_content_review_issue_packet_path"]
            ),
            "review_verdict": str(light_verdict.get("review_verdict", "") or ""),
            "light_content_review_status": str(
                light_verdict.get("light_content_review_status", "") or ""
            ),
            "blocked_reason": str(light_verdict.get("blocked_reason", "") or ""),
        }

    render_manifest = _read_json_object(Path(paths["render_manifest_path"]))
    if render_manifest:
        manifest_payload["render_outputs"] = {
            "render_capture_bundle_path": str(paths["render_capture_bundle_path"]),
            "render_manifest_path": str(paths["render_manifest_path"]),
            "render_manifest_sha256": _file_sha256(Path(paths["render_manifest_path"])),
            "page_index_path": str(paths["page_index_path"]),
            "page_images_dir": str(paths["render_page_images_dir"]),
            "render_capture_status": "completed",
            "capture_quality": str(render_manifest.get("capture_quality", "") or ""),
            "warnings": list(render_manifest.get("warnings", []) or []),
        }

    pdf_review_verdict = _read_json_object(Path(paths["pdf_review_verdict_path"]))
    if pdf_review_verdict:
        manifest_payload["pdf_review_outputs"] = {
            "pdf_review_bundle_path": str(paths["pdf_review_bundle_path"]),
            "pdf_review_verdict_path": str(paths["pdf_review_verdict_path"]),
            "pdf_review_issue_packet_path": str(paths["pdf_review_issue_packet_path"]),
            "pdf_review_status": "completed",
            "review_verdict": str(pdf_review_verdict.get("review_verdict", "") or ""),
            "issue_count": int(pdf_review_verdict.get("issue_count", 0) or 0),
            "blocking_issue_count": int(
                pdf_review_verdict.get("blocking_issue_count", 0) or 0
            ),
            "pdf_sha256": str(pdf_review_verdict.get("pdf_sha256", "") or ""),
            "page_budget_record_sha256": str(
                pdf_review_verdict.get("page_budget_record_sha256", "") or ""
            ),
        }


def _page_budget_content_revision_required(payload: dict[str, Any]) -> bool:
    if str(payload.get("page_budget_status", "") or "") == "completed":
        return False
    blocked_reason = str(payload.get("blocked_reason", "") or "")
    if blocked_reason == "page_budget_target_not_reached":
        return True
    return bool(
        blocked_reason == "limitations_boundary_not_restored"
        and payload.get("limitations_boundary_retry_needed", False)
    )


def _citation_verification_refresh_required_for_promote(
    paths: dict[str, Path],
) -> bool:
    verdict_path = Path(paths["citation_verification_verdict_path"])
    draft_path = Path(paths["paper_codex_v2_path"])
    grounding_path = Path(paths["paper_codex_v2_grounding_path"])
    normalization_record_path = Path(paths["writer_normalization_record_path"])
    required_paths = [
        verdict_path,
        draft_path,
        grounding_path,
        normalization_record_path,
    ]
    if not all(path.exists() for path in required_paths):
        return False
    verdict_payload = _read_json_object(verdict_path)
    grounding_payload = _read_json_object(grounding_path)
    normalization_record_payload = _read_json_object(normalization_record_path)
    if not verdict_payload or not grounding_payload or not normalization_record_payload:
        return True
    expected_current_hashes = {
        "reviewed_draft_sha256": _file_sha256(draft_path),
        "reviewed_grounding_sha256": _json_payload_sha256(grounding_payload),
        "reviewed_normalization_record_sha256": _json_payload_sha256(
            normalization_record_payload
        ),
    }
    for key, current_hash in expected_current_hashes.items():
        recorded_hash = str(verdict_payload.get(key, "") or "").strip()
        if not recorded_hash or recorded_hash != current_hash:
            return True
    return False


def _a_block_legacy_dependency_audit(
    *,
    canonical_paths: dict[str, str],
    compatibility_paths: dict[str, str],
    compatibility_fields: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    consumer_audit = build_a_block_compatibility_consumer_audit()
    return {
        "status": "compatibility_outputs_tracked",
        "scope": "paper_stage_v2_a_block",
        "canonical_external_subflow_order": [
            "evidence_packaging",
            "artifact_preparation",
            "writeup_input_materialization",
        ],
        "canonical_path_fields": sorted(canonical_paths),
        "compatibility_path_fields": sorted(compatibility_paths),
        "legacy_top_level_fields": {
            field_name: {
                "field_role": str(field_policy.get("field_role", "") or ""),
                "canonical_path_field": str(
                    field_policy.get("canonical_path_field", "") or ""
                ),
                "canonical_owner_subflow_id": str(
                    field_policy.get("canonical_owner_subflow_id", "") or ""
                ),
                "canonical_owner_output_key": str(
                    field_policy.get("canonical_owner_output_key", "") or ""
                ),
                "compatibility_status": str(
                    field_policy.get("compatibility_status", "") or ""
                ),
                "removal_condition": str(
                    field_policy.get("removal_condition", "") or ""
                ),
            }
            for field_name, field_policy in compatibility_fields.items()
        },
        "compatibility_bundle_paths": dict(compatibility_paths),
        "canonical_replacement_fields": {
            key: list(value)
            for key, value in A_BLOCK_CANONICAL_REPLACEMENT_FIELDS.items()
        },
        "compatibility_removal_candidates": list(
            consumer_audit["compatibility_removal_candidates"]
        ),
        "consumer_audit_status": str(consumer_audit["consumer_audit_status"]),
        "internal_compatibility_consumers": dict(
            consumer_audit["internal_compatibility_consumers"]
        ),
        "active_compatibility_removal_blockers": list(
            consumer_audit["active_compatibility_removal_blockers"]
        ),
        "active_compatibility_removal_blocker_count": int(
            consumer_audit["active_compatibility_removal_blocker_count"]
        ),
        "compatibility_removal_blockers": list(
            consumer_audit["active_compatibility_removal_blockers"]
        ),
        "completion_gate": (
            "A_BLOCK_DONE permits compatibility outputs only as temporary shims. "
            "They become concrete removal blockers only when a downstream consumer "
            "outside explicit compatibility tests or shims still requires them."
        ),
    }


def _a_block_stage_io_policy(
    *,
    paths: dict[str, Path],
) -> tuple[dict[str, str], dict[str, str], dict[str, Any], dict[str, Any]]:
    canonical_paths = {
        "artifact_plan_path": str(paths["artifact_plan_path"]),
        "artifact_preparation_bundle_path": str(
            paths["artifact_preparation_bundle_path"]
        ),
        "paper_figure_data_path": str(paths["paper_figure_data_path"]),
        "figure_manifest_path": str(paths["figure_manifest_path"]),
        "figure_review_path": str(paths["figure_review_path"]),
        "artifact_visual_qa_path": str(paths["artifact_visual_qa_path"]),
        "figure_cards_manifest_path": str(paths["figure_cards_manifest_path"]),
        "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
        "writeup_inputs_bundle_path": str(paths["writeup_inputs_bundle_path"]),
        "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
    }
    compatibility_paths = {
        "paper_package_artifact_plan_path": str(
            paths["paper_package_artifact_plan_path"]
        ),
        "artifact_planning_bundle_path": str(paths["artifact_planning_bundle_path"]),
        "plot_bundle_path": str(paths["plot_bundle_path"]),
        "hash_refresh_bundle_path": str(paths["hash_refresh_bundle_path"]),
    }
    compatibility_fields = {
        "paper_stage_v2_paper_package_artifact_plan_path": {
            "field_role": "compatibility_pointer",
            "canonical_path_field": "paper_stage_v2_artifact_plan_path",
            "canonical_owner_subflow_id": "artifact_preparation",
            "canonical_owner_output_key": "artifact_plan",
            "compatibility_status": "temporary_legacy_artifact_plan_pointer",
            "removal_condition": (
                "Remove after downstream callers consume "
                "paper_stage_v2_artifact_plan_path and "
                "paper_stage_v2_artifact_preparation_bundle_path."
            ),
        },
        "paper_stage_v2_hash_refresh_bundle_path": {
            "field_role": "compatibility_pointer",
            "canonical_path_field": "paper_stage_v2_a_block_canonical_paths",
            "canonical_owner_subflow_id": "writeup_input_materialization",
            "canonical_owner_output_key": "freeze_metadata",
            "compatibility_status": "temporary_hash_refresh_bundle_pointer",
            "removal_condition": (
                "Remove after downstream callers consume freeze metadata from "
                "writeup_inputs_bundle.json and writeup_inputs_manifest.json."
            ),
        },
    }
    dependency_audit = _a_block_legacy_dependency_audit(
        canonical_paths=canonical_paths,
        compatibility_paths=compatibility_paths,
        compatibility_fields=compatibility_fields,
    )
    policy = {
        "status": "temporary_transition_aid",
        "canonical_external_subflow_order": [
            "evidence_packaging",
            "artifact_preparation",
            "writeup_input_materialization",
        ],
        "canonical_path_fields": sorted(canonical_paths),
        "compatibility_path_fields": sorted(compatibility_paths),
        "deprecated_top_level_fields": sorted(compatibility_fields),
        "compatibility_fields": compatibility_fields,
        "dependency_audit": dependency_audit,
        "removal_condition": (
            "Remove compatibility path fields after downstream callers consume "
            "paper_stage_v2_a_block_canonical_paths and canonical writeup input "
            "materialization freeze metadata directly."
        ),
    }
    return canonical_paths, compatibility_paths, policy, dependency_audit


def _write_writeup_inputs_manifest(
    *,
    paths: dict[str, Path],
    io_contract_path: Path,
) -> None:
    payload = {
        "schema_version": PAPER_STAGE_V2_WRITEUP_INPUTS_MANIFEST_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "implemented": False,
        "paper_path": str(paths["paper_path"]),
        "io_contract_path": str(io_contract_path),
        "notes": [
            "Placeholder writeup_inputs manifest.",
            "The actual writeup_inputs payload will be implemented in a later round.",
        ],
    }
    _write_json(paths["writeup_inputs_manifest_path"], payload)


def _build_io_contract_with_governance(
    paths: dict[str, Path],
    *,
    implemented_subflow_ids: set[str] | None = None,
    materialized_output_files: dict[str, list[str]] | None = None,
    governance_output_files: list[str] | None = None,
) -> dict[str, Any]:
    implemented_ids = set(implemented_subflow_ids or set())
    output_files = {
        str(key): list(value)
        for key, value in (materialized_output_files or {}).items()
    }
    resolved_governance_output_files = list(
        governance_output_files
        if governance_output_files is not None
        else paths.get("_current_governance_output_files", [])
    )
    if resolved_governance_output_files:
        implemented_ids.add("governance_freeze_input_contract_bootstrap")
        output_files.setdefault(
            "governance_freeze_input_contract_bootstrap",
            list(resolved_governance_output_files),
        )
    return build_io_contract(
        paths,
        implemented_subflow_ids=implemented_ids,
        materialized_output_files=output_files,
    )


def _business_subflow_ids_through(last_subflow_id: str) -> list[str]:
    ordered: list[str] = []
    for spec in BUSINESS_SUBFLOW_SPECS:
        subflow_id = str(spec.get("subflow_id", "") or "").strip()
        if not subflow_id:
            continue
        ordered.append(subflow_id)
        if subflow_id == last_subflow_id:
            break
    return ordered


def _materialized_output_files_through(
    *,
    last_subflow_id: str,
    output_files_by_subflow: dict[str, list[str]],
) -> dict[str, list[str]]:
    allowed_ids = set(_business_subflow_ids_through(last_subflow_id))
    return {
        subflow_id: list(output_files)
        for subflow_id, output_files in output_files_by_subflow.items()
        if subflow_id in allowed_ids
    }


def _business_subflow_id_before(subflow_id: str) -> str:
    previous = ""
    for spec in BUSINESS_SUBFLOW_SPECS:
        current = str(spec.get("subflow_id", "") or "").strip()
        if not current:
            continue
        if current == subflow_id:
            return previous
        previous = current
    return ""


WRITEUP_INPUT_RESUME_SUBFLOW_IDS = ("writeup_input_materialization",)
PLANNER_RESUME_SUBFLOW_IDS = ("codex_planner",)
CITATION_PLANNING_RESUME_SUBFLOW_IDS = ("citation_planning",)
WRITER_RESUME_SUBFLOW_IDS = ("codex_writer_draft",)
WRITER_NORMALIZATION_RESUME_SUBFLOW_IDS = ("writer_normalization_hydration",)
CITATION_VERIFICATION_RESUME_SUBFLOW_IDS = ("citation_verification_rebalance",)
CONTENT_REVIEW_FULL_RESUME_SUBFLOW_IDS = ("content_review_full",)
CONTENT_REVIEW_PATCH_LOOP_RESUME_SUBFLOW_IDS = ("content_review_patch_loop",)
PROMOTE_RESUME_SUBFLOW_IDS = ("promote",)
DOWNSTREAM_RESUME_SUBFLOW_IDS = (
    "writeup_compile",
    "page_budget_adjustment_loop",
    "light_content_review",
    "render_capture",
    "pdf_review",
    "review_blocked_patch_loop",
    "route_audit",
    "gate_results_publish_status",
)
ARTIFACT_PREPARATION_RESUME_SUBFLOW_IDS = ("artifact_preparation",)
RESUME_SUBFLOW_IDS = (
    *ARTIFACT_PREPARATION_RESUME_SUBFLOW_IDS,
    *WRITEUP_INPUT_RESUME_SUBFLOW_IDS,
    *PLANNER_RESUME_SUBFLOW_IDS,
    *CITATION_PLANNING_RESUME_SUBFLOW_IDS,
    *WRITER_RESUME_SUBFLOW_IDS,
    *WRITER_NORMALIZATION_RESUME_SUBFLOW_IDS,
    *CITATION_VERIFICATION_RESUME_SUBFLOW_IDS,
    *CONTENT_REVIEW_FULL_RESUME_SUBFLOW_IDS,
    *CONTENT_REVIEW_PATCH_LOOP_RESUME_SUBFLOW_IDS,
    *PROMOTE_RESUME_SUBFLOW_IDS,
    *DOWNSTREAM_RESUME_SUBFLOW_IDS,
)


def _load_existing_subflow_states_for_resume(paths: dict[str, Path]) -> list[dict[str, Any]]:
    if not Path(paths["subflows_path"]).exists():
        raise RuntimeError("paper_stage_v2_resume_missing_subflow_ledger")
    try:
        payload = json.loads(Path(paths["subflows_path"]).read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(
            "paper_stage_v2_resume_invalid_subflow_ledger:" + str(exc).strip()
        ) from exc
    rows = payload.get("subflows", []) if isinstance(payload, dict) else []
    if not isinstance(rows, list):
        raise RuntimeError("paper_stage_v2_resume_invalid_subflow_ledger:subflows")
    existing_by_id = {
        str(row.get("subflow_id", "") or ""): row
        for row in rows
        if isinstance(row, dict) and str(row.get("subflow_id", "") or "").strip()
    }
    subflow_states = build_initial_subflow_states(paths)
    merged: list[dict[str, Any]] = []
    for row in subflow_states:
        existing = existing_by_id.get(str(row.get("subflow_id", "") or ""))
        merged.append(dict(existing) if isinstance(existing, dict) else row)
    return merged


def _subflow_row_by_id(
    subflow_states: list[dict[str, Any]],
    subflow_id: str,
) -> dict[str, Any]:
    return next(
        (
            row
            for row in subflow_states
            if str(row.get("subflow_id", "") or "") == subflow_id
        ),
        {},
    )


def _existing_materialized_output_files_by_subflow(
    subflow_states: list[dict[str, Any]],
) -> dict[str, list[str]]:
    output_files_by_subflow: dict[str, list[str]] = {}
    for row in subflow_states:
        subflow_id = str(row.get("subflow_id", "") or "")
        if not subflow_id:
            continue
        output_files = [
            str(path)
            for path in row.get("output_files", [])
            if str(path or "").strip()
        ]
        if output_files:
            output_files_by_subflow[subflow_id] = output_files
    return output_files_by_subflow


def _assert_resume_upstream_completed(
    *,
    subflow_states: list[dict[str, Any]],
    resume_from_subflow: str,
) -> None:
    if resume_from_subflow not in RESUME_SUBFLOW_IDS:
        raise RuntimeError(
            "paper_stage_v2_resume_unsupported_subflow:" + resume_from_subflow
        )
    ordered_ids = _business_subflow_ids_through(resume_from_subflow)
    upstream_ids = ordered_ids[:-1]
    for subflow_id in upstream_ids:
        row = _subflow_row_by_id(subflow_states, subflow_id)
        if str(row.get("status", "") or "") != "completed":
            raise RuntimeError(
                "paper_stage_v2_resume_upstream_not_completed:"
                + subflow_id
                + ":"
                + (str(row.get("status", "") or "") or "missing")
            )
        missing_outputs = [
            str(path)
            for path in row.get("output_files", [])
            if str(path or "").strip() and not Path(str(path)).exists()
        ]
        if missing_outputs:
            raise RuntimeError(
                "paper_stage_v2_resume_upstream_output_missing:"
                + subflow_id
                + ":"
                + ",".join(missing_outputs)
            )


def _resume_invalidated_subflow_ids(resume_from_subflow: str) -> list[str]:
    if resume_from_subflow in DOWNSTREAM_RESUME_SUBFLOW_IDS:
        resume_index = DOWNSTREAM_RESUME_SUBFLOW_IDS.index(resume_from_subflow)
        return list(DOWNSTREAM_RESUME_SUBFLOW_IDS[resume_index:])
    if resume_from_subflow in (
        "artifact_preparation",
        "writeup_input_materialization",
        "codex_planner",
        "citation_planning",
        "codex_writer_draft",
        "writer_normalization_hydration",
        "citation_verification_rebalance",
        "content_review_full",
        "content_review_patch_loop",
        "promote",
    ):
        invalidated_ids = []
        reached_resume_subflow = False
        for spec in BUSINESS_SUBFLOW_SPECS:
            subflow_id = str(spec.get("subflow_id", "") or "").strip()
            if not subflow_id:
                continue
            if subflow_id == resume_from_subflow:
                reached_resume_subflow = True
            if reached_resume_subflow:
                invalidated_ids.append(subflow_id)
        return invalidated_ids
    raise RuntimeError("paper_stage_v2_resume_unsupported_subflow:" + resume_from_subflow)


def _invalidate_resume_downstream_subflows(
    *,
    subflow_states: list[dict[str, Any]],
    resume_from_subflow: str,
) -> list[dict[str, Any]]:
    invalidated_states = subflow_states
    for subflow_id in _resume_invalidated_subflow_ids(resume_from_subflow):
        invalidated_states = update_subflow_state(
            invalidated_states,
            subflow_id=subflow_id,
            status="not_implemented",
            inputs_ready=False,
            outputs_present=False,
            implemented=False,
            notes=[
                "Invalidated by resume from "
                + resume_from_subflow
                + "; this subflow must be rerun before its outputs can be trusted.",
            ],
            output_files=[],
            started_at="",
            finished_at="",
        )
    return invalidated_states


def _resume_record_status(paths: dict[str, Path], path_key: str, field: str) -> str:
    path = Path(paths[path_key])
    if not path.exists():
        return ""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return ""
    if not isinstance(payload, dict):
        return ""
    return str(payload.get(field, "") or "").strip()


def _persist_resume_terminal(
    *,
    paths: dict[str, Path],
    request_payload: dict[str, Any],
    subflow_states: list[dict[str, Any]],
    final_success: bool,
    final_published: bool,
    final_reason: str,
    current_content_review_patch_contract_path: str = "",
    current_promote_status: str = "",
    current_promote_blocked_reason: str = "",
    current_page_budget_status: str = "",
    current_page_budget_blocked_reason: str = "",
    current_light_content_review_status: str = "",
    current_light_content_review_blocked_reason: str = "",
    current_review_blocked_patch_record_path: str = "",
    current_review_blocked_patch_contract_path: str = "",
    current_route_audit_path: str = "",
    current_route_audit_status: str = "",
    current_publish_bundle_path: str = "",
    current_publish_gate_path: str = "",
    current_gate_decision: str = "",
    current_publish_blocked_reason: str = "",
    current_publish_blocking_issue_count: int = 0,
) -> tuple[dict[str, Any], dict[str, Any]]:
    status_payload = build_status_payload(
        paths=paths,
        subflow_states=subflow_states,
        success=final_success,
        reason=final_reason,
        published=final_published,
        promote_status=current_promote_status,
        promote_blocked_reason=current_promote_blocked_reason,
        page_budget_status=current_page_budget_status,
        page_budget_blocked_reason=current_page_budget_blocked_reason,
        light_content_review_status=current_light_content_review_status,
        light_content_review_blocked_reason=current_light_content_review_blocked_reason,
        review_blocked_patch_record_path=current_review_blocked_patch_record_path,
        review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        route_audit_path=current_route_audit_path,
        publish_bundle_path=current_publish_bundle_path,
        route_audit_status=current_route_audit_status,
        publish_gate_path=current_publish_gate_path,
        gate_decision=current_gate_decision,
        publish_blocked_reason=current_publish_blocked_reason,
        publish_blocking_issue_count=current_publish_blocking_issue_count,
    )
    audit_payload = build_audit_payload(
        paths=paths,
        subflow_states=subflow_states,
        success=final_success,
        reason=final_reason,
        published=final_published,
        review_blocked_patch_record_path=current_review_blocked_patch_record_path,
        review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        route_audit_path=current_route_audit_path,
        publish_bundle_path=current_publish_bundle_path,
        route_audit_status=current_route_audit_status,
        publish_gate_path=current_publish_gate_path,
        gate_decision=current_gate_decision,
        publish_blocked_reason=current_publish_blocked_reason,
        publish_blocking_issue_count=current_publish_blocking_issue_count,
        status_payload=status_payload,
    )
    persist_error = _persist_terminal_outputs(
        paths=paths,
        subflow_states=subflow_states,
        request_payload=request_payload,
        status_payload=status_payload,
        audit_payload=audit_payload,
        reason=final_reason,
        success=final_success,
        published=final_published,
        content_review_patch_contract_path=current_content_review_patch_contract_path,
        review_blocked_patch_record_path=current_review_blocked_patch_record_path,
        review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        route_audit_path=current_route_audit_path,
        route_audit_status=current_route_audit_status,
        publish_bundle_path=current_publish_bundle_path,
        publish_gate_path=current_publish_gate_path,
        gate_decision=current_gate_decision,
        publish_blocked_reason=current_publish_blocked_reason,
        publish_blocking_issue_count=current_publish_blocking_issue_count,
    )
    if persist_error:
        raise RuntimeError("paper_stage_v2_resume_terminal_persist_failed:" + persist_error)
    return status_payload, audit_payload


def _persist_resume_progress(
    *,
    paths: dict[str, Path],
    subflow_states: list[dict[str, Any]],
    last_subflow_id: str,
    output_files_by_subflow: dict[str, list[str]],
) -> None:
    _write_json(paths["subflows_path"], _subflows_payload(subflow_states))
    io_contract = _build_io_contract_with_governance(
        paths,
        implemented_subflow_ids=set(_business_subflow_ids_through(last_subflow_id)),
        materialized_output_files=_materialized_output_files_through(
            last_subflow_id=last_subflow_id,
            output_files_by_subflow=output_files_by_subflow,
        ),
    )
    _write_json(paths["io_contract_path"], io_contract)


def _complete_artifact_preparation_subflow(
    *,
    paths: dict[str, Path],
    subflow_states: list[dict[str, Any]],
    output_files_by_subflow: dict[str, list[str]],
    started_at: str,
    completion_note_prefix: str = "Artifact preparation owns",
) -> tuple[list[dict[str, Any]], dict[str, list[str]], dict[str, Any]]:
    artifact_preparation_payloads = run_artifact_preparation(paths=paths)
    artifact_planning_payloads = artifact_preparation_payloads["artifact_planning"]
    plotting_output_files = artifact_preparation_payloads["plotting_output_files"]
    artifact_preparation_output_files = artifact_preparation_payloads[
        "artifact_preparation_output_files"
    ]
    subflow_states = _update_legacy_a_block_compatibility_state(
        subflow_states,
        paths=paths,
        subflow_id="artifact_planning",
        status="completed",
        inputs_ready=True,
        outputs_present=True,
        implemented=True,
        notes=[
            "Compatibility status mirror: artifact planning is owned by artifact_preparation.",
            "Main-text retention, appendix allowance, and drop allowance remain explicit in the planning contract.",
        ],
        output_files=artifact_planning_payloads["output_files"],
        started_at=started_at,
        finished_at=utc_now_iso(),
        canonical_owner_subflow_id="artifact_preparation",
        canonical_owner_output_key="artifact_plan",
        compatibility_output_key="paper_package_artifact_plan_json",
    )
    output_files_by_subflow["artifact_planning"] = artifact_planning_payloads[
        "output_files"
    ]
    subflow_states = _update_legacy_a_block_compatibility_state(
        subflow_states,
        paths=paths,
        subflow_id="artifact_plan_local_plotting",
        status="completed",
        inputs_ready=True,
        outputs_present=True,
        implemented=True,
        notes=[
            "Compatibility status mirror: plotting, visual QA, and figure cards are owned by artifact_preparation.",
            "Blocked artifacts are recorded explicitly; missing review coverage fails artifact_preparation before writeup_inputs.",
        ],
        output_files=plotting_output_files,
        started_at=started_at,
        finished_at=utc_now_iso(),
        canonical_owner_subflow_id="artifact_preparation",
        canonical_owner_output_key="artifact_preparation_bundle",
        compatibility_output_key="plot_bundle_json",
    )
    subflow_states = update_subflow_state(
        subflow_states,
        subflow_id="artifact_preparation",
        status="completed",
        inputs_ready=True,
        outputs_present=True,
        implemented=True,
        notes=[
            completion_note_prefix
            + " the validated artifact planning, rendering, visual QA, and compatibility bundle boundary.",
            "Legacy artifact_planning and artifact_plan_local_plotting rows are compatibility mirrors.",
        ],
        output_files=artifact_preparation_output_files,
        started_at=started_at,
        finished_at=utc_now_iso(),
    )
    output_files_by_subflow["artifact_plan_local_plotting"] = plotting_output_files
    output_files_by_subflow["artifact_preparation"] = artifact_preparation_output_files
    return subflow_states, output_files_by_subflow, artifact_preparation_payloads


def _mark_artifact_preparation_failed(
    *,
    paths: dict[str, Path],
    subflow_states: list[dict[str, Any]],
    output_files_by_subflow: dict[str, list[str]],
    started_at: str,
    error_text: str,
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    planning_failed = not all(
        Path(path).exists()
        for path in (
            paths["paper_package_artifact_plan_path"],
            paths["artifact_plan_path"],
            paths["artifact_planning_bundle_path"],
        )
    )
    if planning_failed:
        subflow_states = _update_legacy_a_block_compatibility_state(
            subflow_states,
            paths=paths,
            subflow_id="artifact_planning",
            status="failed",
            inputs_ready=_artifact_planning_failure_inputs_ready(error_text),
            outputs_present=False,
            implemented=True,
            notes=[
                "artifact_preparation failed during internal artifact_planning step: "
                + error_text,
            ],
            output_files=[],
            started_at=started_at,
            finished_at=utc_now_iso(),
            canonical_owner_subflow_id="artifact_preparation",
            canonical_owner_output_key="artifact_plan",
            compatibility_output_key="paper_package_artifact_plan_json",
        )
        subflow_states = update_subflow_state(
            subflow_states,
            subflow_id="artifact_preparation",
            status="failed",
            inputs_ready=_artifact_planning_failure_inputs_ready(error_text),
            outputs_present=False,
            implemented=True,
            notes=[
                "artifact_preparation failed during internal artifact_planning step: "
                + error_text,
            ],
            output_files=[],
            started_at=started_at,
            finished_at=utc_now_iso(),
        )
    else:
        artifact_planning_output_files = [
            str(paths["paper_package_artifact_plan_path"]),
            str(paths["artifact_plan_path"]),
        ]
        subflow_states = _update_legacy_a_block_compatibility_state(
            subflow_states,
            paths=paths,
            subflow_id="artifact_planning",
            status="completed",
            inputs_ready=True,
            outputs_present=True,
            implemented=True,
            notes=[
                "Compatibility status mirror: artifact planning is owned by artifact_preparation.",
            ],
            output_files=artifact_planning_output_files,
            started_at=started_at,
            finished_at=utc_now_iso(),
            canonical_owner_subflow_id="artifact_preparation",
            canonical_owner_output_key="artifact_plan",
            compatibility_output_key="paper_package_artifact_plan_json",
        )
        output_files_by_subflow["artifact_planning"] = artifact_planning_output_files
        subflow_states = _update_legacy_a_block_compatibility_state(
            subflow_states,
            paths=paths,
            subflow_id="artifact_plan_local_plotting",
            status="failed",
            inputs_ready=True,
            outputs_present=False,
            implemented=True,
            notes=[
                "artifact_preparation failed during internal artifact_plan_local_plotting step: "
                + error_text,
            ],
            output_files=[],
            started_at=started_at,
            finished_at=utc_now_iso(),
            canonical_owner_subflow_id="artifact_preparation",
            canonical_owner_output_key="artifact_preparation_bundle",
            compatibility_output_key="plot_bundle_json",
        )
        subflow_states = update_subflow_state(
            subflow_states,
            subflow_id="artifact_preparation",
            status="failed",
            inputs_ready=True,
            outputs_present=False,
            implemented=True,
            notes=[
                "artifact_preparation failed during internal artifact_plan_local_plotting step: "
                + error_text,
            ],
            output_files=[],
            started_at=started_at,
            finished_at=utc_now_iso(),
        )
    return subflow_states, output_files_by_subflow


def _complete_writeup_input_materialization_subflow(
    *,
    paths: dict[str, Path],
    subflow_states: list[dict[str, Any]],
    output_files_by_subflow: dict[str, list[str]],
    started_at: str,
    legacy_note_prefix: str = "V2-native writeup inputs",
    completion_note_prefix: str = "Writeup input materialization owns",
) -> tuple[list[dict[str, Any]], dict[str, list[str]], dict[str, Any]]:
    writeup_inputs_payloads = build_writeup_inputs_materialization_payloads(
        paths=paths,
    )
    _write_json(
        paths["writeup_inputs_paper_context_path"],
        writeup_inputs_payloads["paper_context_compact"],
    )
    _write_json(
        paths["writeup_inputs_claim_index_path"],
        writeup_inputs_payloads["claim_index"],
    )
    _write_json(
        paths["writeup_inputs_evidence_index_path"],
        writeup_inputs_payloads["evidence_index"],
    )
    _write_json(
        paths["writeup_inputs_figure_inventory_path"],
        writeup_inputs_payloads["figure_inventory"],
    )
    _write_json(
        paths["writeup_inputs_table_inventory_path"],
        writeup_inputs_payloads["table_inventory"],
    )
    _write_json(
        paths["writeup_inputs_reference_layout_profile_path"],
        writeup_inputs_payloads["reference_layout_profile"],
    )
    section_packet_paths = {
        "abstract": paths["writeup_inputs_abstract_packet_path"],
        "introduction": paths["writeup_inputs_introduction_packet_path"],
        "related_work": paths["writeup_inputs_related_work_packet_path"],
        "methodology": paths["writeup_inputs_methodology_packet_path"],
        "experiments": paths["writeup_inputs_experiments_packet_path"],
        "conclusion": paths["writeup_inputs_conclusion_packet_path"],
        "appendix": paths["writeup_inputs_appendix_packet_path"],
    }
    for section_id, section_path in section_packet_paths.items():
        _write_json(
            section_path,
            writeup_inputs_payloads["section_packets"][section_id],
        )
    _write_json(
        paths["writeup_inputs_manifest_path"],
        writeup_inputs_payloads["writeup_manifest"],
    )
    _write_json(
        paths["planner_input_bundle_path"],
        writeup_inputs_payloads["planner_input_bundle"],
    )
    _write_json(
        paths["citation_planning_bundle_path"],
        writeup_inputs_payloads["citation_planning_bundle"],
    )

    bundle_payload = dict(writeup_inputs_payloads["writeup_inputs_bundle"])
    output_files_without_bundle = [
        path
        for path in writeup_inputs_payloads["output_files"]
        if Path(path).resolve()
        != Path(paths["writeup_inputs_bundle_path"]).resolve()
    ]
    missing_core_outputs = [
        path for path in output_files_without_bundle if not Path(path).exists()
    ]
    bundle_payload["completion_contract_satisfied"] = len(missing_core_outputs) == 0
    bundle_payload["missing_core_outputs"] = missing_core_outputs
    _write_json(paths["writeup_inputs_bundle_path"], bundle_payload)
    if missing_core_outputs:
        raise RuntimeError(
            "writeup_inputs_and_bundle_materialization completion contract unsatisfied: "
            + ", ".join(missing_core_outputs[:8])
        )
    subflow_states = _update_legacy_a_block_compatibility_state(
        subflow_states,
        paths=paths,
        subflow_id="writeup_inputs_and_bundle_materialization",
        status="completed",
        inputs_ready=True,
        outputs_present=True,
        implemented=True,
        notes=[
            legacy_note_prefix
            + ", section packets, and reader bundles were materialized.",
            "Table inventory is explicit and sourced only from visual-QA-cleared artifacts.",
        ],
        output_files=writeup_inputs_payloads["output_files"],
        started_at=started_at,
        finished_at=utc_now_iso(),
        canonical_owner_subflow_id="writeup_input_materialization",
        canonical_owner_output_key="writeup_inputs_bundle",
    )
    subflow_states = update_subflow_state(
        subflow_states,
        subflow_id="writeup_input_materialization",
        status="completed",
        inputs_ready=True,
        outputs_present=True,
        implemented=True,
        notes=[
            completion_note_prefix
            + " freeze metadata, planner inputs, citation-planning inputs, and compatibility freeze outputs.",
            "Legacy writeup_inputs_and_bundle_materialization is a compatibility status mirror; route_plot_hash_refresh remains only as a compatibility API/file output.",
        ],
        output_files=writeup_inputs_payloads["output_files"],
        started_at=started_at,
        finished_at=utc_now_iso(),
    )
    output_files_by_subflow[
        "writeup_inputs_and_bundle_materialization"
    ] = writeup_inputs_payloads["output_files"]
    output_files_by_subflow[
        "writeup_input_materialization"
    ] = writeup_inputs_payloads["output_files"]
    return subflow_states, output_files_by_subflow, writeup_inputs_payloads


def _mark_writeup_input_materialization_failed(
    *,
    paths: dict[str, Path],
    subflow_states: list[dict[str, Any]],
    started_at: str,
    error_text: str,
) -> list[dict[str, Any]]:
    subflow_states = _update_legacy_a_block_compatibility_state(
        subflow_states,
        paths=paths,
        subflow_id="writeup_inputs_and_bundle_materialization",
        status="failed",
        inputs_ready=True,
        outputs_present=False,
        implemented=True,
        notes=[
            "writeup_inputs_and_bundle_materialization failed before completion: "
            + error_text,
        ],
        output_files=[],
        started_at=started_at,
        finished_at=utc_now_iso(),
        canonical_owner_subflow_id="writeup_input_materialization",
        canonical_owner_output_key="writeup_inputs_bundle",
    )
    return update_subflow_state(
        subflow_states,
        subflow_id="writeup_input_materialization",
        status="failed",
        inputs_ready=True,
        outputs_present=False,
        implemented=True,
        notes=[
            "writeup_input_materialization failed before completion: "
            + error_text,
        ],
        output_files=[],
        started_at=started_at,
        finished_at=utc_now_iso(),
    )


def _complete_codex_planner_subflow(
    *,
    paths: dict[str, Path],
    request_payload: dict[str, Any],
    subflow_states: list[dict[str, Any]],
    output_files_by_subflow: dict[str, list[str]],
    started_at: str,
    completion_note_prefix: str = "Real paper plan and planner raw/normalized audit artifacts were materialized.",
) -> tuple[list[dict[str, Any]], dict[str, list[str]], dict[str, Any]]:
    planner_payloads = run_codex_planner(paths=paths)
    manifest_payload = _manifest_payload(
        paths=paths,
        request_payload=request_payload,
    )
    manifest_payload["implemented"] = False
    manifest_payload["status"] = "partial_development"
    manifest_payload["paper_source_mode"] = "v2_planner_only"
    manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
        "codex_planner"
    )
    manifest_payload["writeup_outputs"] = {
        "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
        "paper_context_compact_path": str(
            paths["writeup_inputs_paper_context_path"]
        ),
        "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
        "evidence_index_path": str(paths["writeup_inputs_evidence_index_path"]),
        "figure_inventory_path": str(paths["writeup_inputs_figure_inventory_path"]),
        "table_inventory_path": str(paths["writeup_inputs_table_inventory_path"]),
        "reference_layout_profile_path": str(
            paths["writeup_inputs_reference_layout_profile_path"]
        ),
        "section_packets_dir": str(paths["writeup_inputs_section_packets_dir"]),
        "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
        "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
    }
    manifest_payload["planner_outputs"] = {
        "paper_plan_path": str(paths["paper_plan_path"]),
        "codex_planner_raw_output_path": str(paths["codex_planner_raw_output_path"]),
        "codex_planner_output_path": str(paths["codex_planner_output_path"]),
    }
    manifest_payload["notes"] = [
        "Partial-development manifest for paper stage V2.",
        "The V2 Codex planner is now an independent subflow boundary before writer draft generation.",
    ]
    _write_json(paths["manifest_path"], manifest_payload)

    missing_core_outputs = [
        path for path in planner_payloads["output_files"] if not Path(path).exists()
    ]
    if missing_core_outputs:
        raise RuntimeError(
            "codex_planner completion contract unsatisfied: "
            + ", ".join(missing_core_outputs[:8])
        )
    planner_status = (
        "blocked" if planner_payloads.get("plan_blocked", False) else "completed"
    )
    planner_notes = [
        completion_note_prefix,
        "The planner contract is lineage-bound to frozen Step 5 writeup inputs and carries explicit section budgets, section payloads, appendix assignments, and page-pressure trimming order.",
    ]
    if planner_payloads.get("plan_blocked", False):
        planner_notes.append(
            "Planner produced explicit plan_blocked reasons, so writer draft generation was halted before Step 8."
        )
    subflow_states = update_subflow_state(
        subflow_states,
        subflow_id="codex_planner",
        status=planner_status,
        inputs_ready=True,
        outputs_present=True,
        implemented=True,
        notes=planner_notes,
        output_files=planner_payloads["output_files"],
        started_at=started_at,
        finished_at=utc_now_iso(),
    )
    output_files_by_subflow["codex_planner"] = planner_payloads["output_files"]
    io_contract = _build_io_contract_with_governance(
        paths,
        implemented_subflow_ids=set(_business_subflow_ids_through("codex_planner")),
        materialized_output_files=_materialized_output_files_through(
            last_subflow_id="codex_planner",
            output_files_by_subflow=output_files_by_subflow,
        ),
    )
    _write_json(paths["io_contract_path"], io_contract)
    if planner_payloads.get("plan_blocked", False):
        raise _CodexPlannerStageBlocked(
            str(
                planner_payloads.get("plan_blocked_reason", "")
                or "planner_plan_blocked"
            )
        )
    return subflow_states, output_files_by_subflow, planner_payloads


def _mark_codex_planner_failed(
    *,
    subflow_states: list[dict[str, Any]],
    started_at: str,
    error_text: str,
    preserved_outputs: list[str] | None = None,
) -> list[dict[str, Any]]:
    return update_subflow_state(
        subflow_states,
        subflow_id="codex_planner",
        status="failed",
        inputs_ready=True,
        outputs_present=False,
        implemented=True,
        notes=[
            "codex_planner failed before completion: " + error_text,
        ],
        output_files=list(preserved_outputs or []),
        started_at=started_at,
        finished_at=utc_now_iso(),
    )


def _complete_citation_planning_subflow(
    *,
    paths: dict[str, Path],
    request_payload: dict[str, Any],
    subflow_states: list[dict[str, Any]],
    output_files_by_subflow: dict[str, list[str]],
    started_at: str,
    paper_plan_payload: dict[str, Any] | None = None,
    completion_note_prefix: str = "A frozen citation_candidate_set was materialized after planner completion and before writer draft generation.",
) -> tuple[list[dict[str, Any]], dict[str, list[str]], dict[str, Any]]:
    resolved_paper_plan = (
        dict(paper_plan_payload)
        if isinstance(paper_plan_payload, dict) and paper_plan_payload
        else json.loads(Path(paths["paper_plan_path"]).read_text(encoding="utf-8"))
    )
    citation_planning_payloads = run_citation_planning(
        paths=paths,
        paper_plan_payload=resolved_paper_plan,
    )
    manifest_payload = _manifest_payload(
        paths=paths,
        request_payload=request_payload,
    )
    manifest_payload["implemented"] = False
    manifest_payload["status"] = "partial_development"
    manifest_payload["paper_source_mode"] = "v2_planner_citation_ready"
    manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
        "citation_planning"
    )
    manifest_payload["writeup_outputs"] = {
        "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
        "paper_context_compact_path": str(
            paths["writeup_inputs_paper_context_path"]
        ),
        "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
        "evidence_index_path": str(paths["writeup_inputs_evidence_index_path"]),
        "figure_inventory_path": str(paths["writeup_inputs_figure_inventory_path"]),
        "table_inventory_path": str(paths["writeup_inputs_table_inventory_path"]),
        "reference_layout_profile_path": str(
            paths["writeup_inputs_reference_layout_profile_path"]
        ),
        "section_packets_dir": str(paths["writeup_inputs_section_packets_dir"]),
        "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
        "citation_planning_bundle_path": str(paths["citation_planning_bundle_path"]),
    }
    manifest_payload["planner_outputs"] = {
        "paper_plan_path": str(paths["paper_plan_path"]),
        "codex_planner_raw_output_path": str(paths["codex_planner_raw_output_path"]),
        "codex_planner_output_path": str(paths["codex_planner_output_path"]),
    }
    manifest_payload["citation_outputs"] = {
        "citation_candidate_set_path": str(paths["citation_candidate_set_path"]),
        "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
    }
    manifest_payload["notes"] = [
        "Partial-development manifest for paper stage V2.",
        "Planner completion is now followed by an explicit citation-candidate freeze before writer draft generation.",
    ]
    _write_json(paths["manifest_path"], manifest_payload)

    missing_core_outputs = [
        path
        for path in citation_planning_payloads["output_files"]
        if not Path(path).exists()
    ]
    if missing_core_outputs:
        raise RuntimeError(
            "citation_planning completion contract unsatisfied: "
            + ", ".join(missing_core_outputs[:8])
        )
    subflow_states = update_subflow_state(
        subflow_states,
        subflow_id="citation_planning",
        status="completed",
        inputs_ready=True,
        outputs_present=True,
        implemented=True,
        notes=[
            completion_note_prefix,
            "The final writer bundle is now lineage-bound to the frozen citation candidate set rather than Step 5 alone.",
        ],
        output_files=citation_planning_payloads["output_files"],
        started_at=started_at,
        finished_at=utc_now_iso(),
    )
    output_files_by_subflow["citation_planning"] = citation_planning_payloads[
        "output_files"
    ]
    io_contract = _build_io_contract_with_governance(
        paths,
        implemented_subflow_ids=set(_business_subflow_ids_through("citation_planning")),
        materialized_output_files=_materialized_output_files_through(
            last_subflow_id="citation_planning",
            output_files_by_subflow=output_files_by_subflow,
        ),
    )
    _write_json(paths["io_contract_path"], io_contract)
    return subflow_states, output_files_by_subflow, citation_planning_payloads


def _mark_citation_planning_failed(
    *,
    paths: dict[str, Path],
    subflow_states: list[dict[str, Any]],
    output_files_by_subflow: dict[str, list[str]],
    started_at: str,
    error_text: str,
) -> list[dict[str, Any]]:
    subflow_states = update_subflow_state(
        subflow_states,
        subflow_id="citation_planning",
        status="failed",
        inputs_ready=True,
        outputs_present=False,
        implemented=True,
        notes=[
            "citation_planning failed before completion: " + error_text,
        ],
        output_files=[],
        started_at=started_at,
        finished_at=utc_now_iso(),
    )
    failed_citation_io_contract = _build_io_contract_with_governance(
        paths,
        implemented_subflow_ids=set(_business_subflow_ids_through("codex_planner")),
        materialized_output_files=_materialized_output_files_through(
            last_subflow_id="codex_planner",
            output_files_by_subflow=output_files_by_subflow,
        ),
    )
    _write_json(paths["io_contract_path"], failed_citation_io_contract)
    return subflow_states


def _complete_codex_writer_draft_subflow(
    *,
    paths: dict[str, Path],
    request_payload: dict[str, Any],
    subflow_states: list[dict[str, Any]],
    output_files_by_subflow: dict[str, list[str]],
    started_at: str,
    paper_plan_payload: dict[str, Any] | None = None,
    completion_note_prefix: str = "Raw writer output was materialized from the frozen paper plan and frozen citation candidate set.",
) -> tuple[list[dict[str, Any]], dict[str, list[str]], dict[str, Any]]:
    resolved_paper_plan = (
        dict(paper_plan_payload)
        if isinstance(paper_plan_payload, dict) and paper_plan_payload
        else json.loads(Path(paths["paper_plan_path"]).read_text(encoding="utf-8"))
    )
    writer_payloads = run_codex_writer_draft(
        paths=paths,
        paper_plan_payload=resolved_paper_plan,
        materialize_normalized_draft=False,
    )
    manifest_payload = _manifest_payload(
        paths=paths,
        request_payload=request_payload,
    )
    manifest_payload["implemented"] = False
    manifest_payload["status"] = "partial_development"
    manifest_payload["paper_source_mode"] = "v2_planner_citation_ready"
    manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
        "codex_writer_draft"
    )
    manifest_payload["writeup_outputs"] = {
        "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
        "paper_context_compact_path": str(paths["writeup_inputs_paper_context_path"]),
        "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
        "evidence_index_path": str(paths["writeup_inputs_evidence_index_path"]),
        "figure_inventory_path": str(paths["writeup_inputs_figure_inventory_path"]),
        "table_inventory_path": str(paths["writeup_inputs_table_inventory_path"]),
        "reference_layout_profile_path": str(
            paths["writeup_inputs_reference_layout_profile_path"]
        ),
        "section_packets_dir": str(paths["writeup_inputs_section_packets_dir"]),
        "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
        "citation_planning_bundle_path": str(paths["citation_planning_bundle_path"]),
        "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
    }
    manifest_payload["planner_outputs"] = {
        "paper_plan_path": str(paths["paper_plan_path"]),
        "codex_planner_raw_output_path": str(paths["codex_planner_raw_output_path"]),
        "codex_planner_output_path": str(paths["codex_planner_output_path"]),
    }
    manifest_payload["citation_outputs"] = {
        "citation_candidate_set_path": str(paths["citation_candidate_set_path"]),
    }
    manifest_payload["writer_outputs"] = {
        "codex_writer_output_path": str(paths["codex_writer_output_path"]),
        "paper_codex_v2_raw_path": str(paths["paper_codex_v2_raw_path"]),
    }
    manifest_payload["notes"] = [
        "Partial-development manifest for paper stage V2.",
        "Resume stopped at codex_writer_draft; normalization and hydration remain explicit later subflows.",
    ]
    _write_json(paths["manifest_path"], manifest_payload)

    missing_core_outputs = [
        path for path in writer_payloads["output_files"] if not Path(path).exists()
    ]
    if missing_core_outputs:
        raise RuntimeError(
            "codex_writer_draft completion contract unsatisfied: "
            + ", ".join(missing_core_outputs[:8])
        )
    subflow_states = update_subflow_state(
        subflow_states,
        subflow_id="codex_writer_draft",
        status="completed",
        inputs_ready=True,
        outputs_present=True,
        implemented=True,
        notes=[
            completion_note_prefix,
            "Normalization and hydration remain a separate downstream V2 boundary before content review.",
        ],
        output_files=writer_payloads["output_files"],
        started_at=started_at,
        finished_at=utc_now_iso(),
    )
    output_files_by_subflow["codex_writer_draft"] = writer_payloads["output_files"]
    io_contract = _build_io_contract_with_governance(
        paths,
        implemented_subflow_ids=set(_business_subflow_ids_through("codex_writer_draft")),
        materialized_output_files=_materialized_output_files_through(
            last_subflow_id="codex_writer_draft",
            output_files_by_subflow=output_files_by_subflow,
        ),
    )
    _write_json(paths["io_contract_path"], io_contract)
    return subflow_states, output_files_by_subflow, writer_payloads


def _mark_codex_writer_draft_failed(
    *,
    paths: dict[str, Path],
    subflow_states: list[dict[str, Any]],
    output_files_by_subflow: dict[str, list[str]],
    started_at: str,
    error_text: str,
) -> list[dict[str, Any]]:
    preserved_writer_outputs = [
        str(path)
        for path in (
            paths["codex_writer_output_path"],
            paths["paper_codex_v2_raw_path"],
        )
        if Path(path).exists()
    ]
    subflow_states = update_subflow_state(
        subflow_states,
        subflow_id="codex_writer_draft",
        status="failed",
        inputs_ready=True,
        outputs_present=False,
        implemented=True,
        notes=[
            "codex_writer_draft failed before completion: " + error_text,
        ],
        output_files=preserved_writer_outputs,
        started_at=started_at,
        finished_at=utc_now_iso(),
    )
    failed_writer_io_contract = _build_io_contract_with_governance(
        paths,
        implemented_subflow_ids=set(_business_subflow_ids_through("citation_planning")),
        materialized_output_files=_materialized_output_files_through(
            last_subflow_id="citation_planning",
            output_files_by_subflow=output_files_by_subflow,
        ),
    )
    _write_json(paths["io_contract_path"], failed_writer_io_contract)
    return subflow_states


def _complete_writer_normalization_hydration_subflow(
    *,
    paths: dict[str, Path],
    request_payload: dict[str, Any],
    subflow_states: list[dict[str, Any]],
    output_files_by_subflow: dict[str, list[str]],
    started_at: str,
    planner_context: dict[str, Any] | None = None,
    paper_plan_payload: dict[str, Any] | None = None,
    writer_output_payload: dict[str, Any] | None = None,
    completion_note_prefix: str = "Canonical six-section draft markdown and compact grounding sidecar were materialized from the frozen writer output.",
) -> tuple[list[dict[str, Any]], dict[str, list[str]], dict[str, Any]]:
    materialize_writer_normalization_bundle(
        paths=paths,
        planner_context=planner_context,
        paper_plan_payload=paper_plan_payload,
        writer_output_payload=writer_output_payload,
    )
    writer_normalization_payloads = run_writer_normalization_hydration(
        paths=paths,
        planner_context=planner_context,
        paper_plan_payload=paper_plan_payload,
        writer_output_payload=writer_output_payload,
    )
    manifest_payload = _manifest_payload(
        paths=paths,
        request_payload=request_payload,
    )
    manifest_payload["implemented"] = False
    manifest_payload["status"] = "partial_development"
    manifest_payload["paper_path"] = str(paths["paper_codex_v2_path"])
    manifest_payload["paper_source_mode"] = "v2_planner_writer_draft"
    manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
        "writer_normalization_hydration"
    )
    manifest_payload["writeup_outputs"] = {
        "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
        "paper_context_compact_path": str(paths["writeup_inputs_paper_context_path"]),
        "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
        "evidence_index_path": str(paths["writeup_inputs_evidence_index_path"]),
        "figure_inventory_path": str(paths["writeup_inputs_figure_inventory_path"]),
        "table_inventory_path": str(paths["writeup_inputs_table_inventory_path"]),
        "reference_layout_profile_path": str(
            paths["writeup_inputs_reference_layout_profile_path"]
        ),
        "section_packets_dir": str(paths["writeup_inputs_section_packets_dir"]),
        "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
        "citation_planning_bundle_path": str(paths["citation_planning_bundle_path"]),
        "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
        "writer_normalization_bundle_path": str(
            paths["writer_normalization_bundle_path"]
        ),
    }
    manifest_payload["planner_outputs"] = {
        "paper_plan_path": str(paths["paper_plan_path"]),
        "codex_planner_raw_output_path": str(paths["codex_planner_raw_output_path"]),
        "codex_planner_output_path": str(paths["codex_planner_output_path"]),
    }
    manifest_payload["citation_outputs"] = {
        "citation_candidate_set_path": str(paths["citation_candidate_set_path"]),
    }
    manifest_payload["draft_outputs"] = {
        "codex_writer_output_path": str(paths["codex_writer_output_path"]),
        "paper_codex_v2_raw_path": str(paths["paper_codex_v2_raw_path"]),
        "paper_codex_v2_path": str(paths["paper_codex_v2_path"]),
        "paper_codex_v2_grounding_path": str(paths["paper_codex_v2_grounding_path"]),
        "writer_normalization_record_path": str(
            paths["writer_normalization_record_path"]
        ),
        "writer_normalization_preview_tex_path": str(
            paths["writer_normalization_preview_tex_path"]
        ),
    }
    manifest_payload["notes"] = [
        "Partial-development manifest for paper stage V2.",
        "Writer normalization/hydration produced the canonical V2 review draft, compact grounding, normalization lineage record, and LaTeX hydration preview.",
    ]
    _write_json(paths["manifest_path"], manifest_payload)

    missing_core_outputs = [
        path
        for path in writer_normalization_payloads["output_files"]
        if not Path(path).exists()
    ]
    if missing_core_outputs:
        raise RuntimeError(
            "writer_normalization_hydration completion contract unsatisfied: "
            + ", ".join(missing_core_outputs[:8])
        )
    subflow_states = update_subflow_state(
        subflow_states,
        subflow_id="writer_normalization_hydration",
        status="completed",
        inputs_ready=True,
        outputs_present=True,
        implemented=True,
        notes=[
            completion_note_prefix,
            "A dedicated normalization record and LaTeX hydration preview now bound the reviewable draft before content review.",
        ],
        output_files=writer_normalization_payloads["output_files"],
        started_at=started_at,
        finished_at=utc_now_iso(),
    )
    output_files_by_subflow["writer_normalization_hydration"] = (
        writer_normalization_payloads["output_files"]
    )
    io_contract = _build_io_contract_with_governance(
        paths,
        implemented_subflow_ids=set(
            _business_subflow_ids_through("writer_normalization_hydration")
        ),
        materialized_output_files=_materialized_output_files_through(
            last_subflow_id="writer_normalization_hydration",
            output_files_by_subflow=output_files_by_subflow,
        ),
    )
    _write_json(paths["io_contract_path"], io_contract)
    return subflow_states, output_files_by_subflow, writer_normalization_payloads


def _mark_writer_normalization_hydration_failed(
    *,
    paths: dict[str, Path],
    subflow_states: list[dict[str, Any]],
    output_files_by_subflow: dict[str, list[str]],
    started_at: str,
    error_text: str,
) -> list[dict[str, Any]]:
    subflow_states = update_subflow_state(
        subflow_states,
        subflow_id="writer_normalization_hydration",
        status="failed",
        inputs_ready=_writer_normalization_failure_inputs_ready(error_text),
        outputs_present=False,
        implemented=True,
        notes=[
            "writer_normalization_hydration failed before completion: " + error_text,
        ],
        output_files=[],
        started_at=started_at,
        finished_at=utc_now_iso(),
    )
    failed_writer_normalization_io_contract = _build_io_contract_with_governance(
        paths,
        implemented_subflow_ids=set(_business_subflow_ids_through("codex_writer_draft")),
        materialized_output_files=_materialized_output_files_through(
            last_subflow_id="codex_writer_draft",
            output_files_by_subflow=output_files_by_subflow,
        ),
    )
    _write_json(paths["io_contract_path"], failed_writer_normalization_io_contract)
    return subflow_states


def _complete_citation_verification_rebalance_subflow_for_resume(
    *,
    paths: dict[str, Path],
    request_payload: dict[str, Any],
    subflow_states: list[dict[str, Any]],
    output_files_by_subflow: dict[str, list[str]],
    started_at: str,
) -> tuple[list[dict[str, Any]], dict[str, list[str]], dict[str, Any], str]:
    citation_verification_payloads = run_citation_verification_rebalance(paths=paths)
    if not citation_verification_payloads.get(
        "completion_contract_satisfied", False
    ):
        raise RuntimeError("citation_verification_rebalance completion contract unsatisfied")

    blocking_issue_count = int(
        citation_verification_payloads.get("blocking_issue_count", 0) or 0
    )
    blocking_issue_ids = [
        str(issue_id)
        for issue_id in citation_verification_payloads.get("issue_ids", [])
        if str(issue_id).strip()
    ]
    citation_verification_blocked_reason = ""
    if blocking_issue_count > 0:
        citation_verification_blocked_reason = (
            "citation_verification_blocking_issues:"
            + (
                ",".join(blocking_issue_ids)
                if blocking_issue_ids
                else str(blocking_issue_count)
            )
        )

    final_reason = (
        f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {citation_verification_blocked_reason}"
        if citation_verification_blocked_reason
        else "paper_stage_v2_resumed_through_citation_verification_rebalance"
    )
    manifest_payload = _manifest_payload(
        paths=paths,
        request_payload=request_payload,
    )
    manifest_payload["success"] = False
    manifest_payload["reason"] = final_reason
    manifest_payload["published"] = False
    manifest_payload["implemented"] = False
    manifest_payload["status"] = "partial_development"
    manifest_payload["paper_path"] = str(paths["paper_codex_v2_path"])
    manifest_payload["paper_source_mode"] = "v2_planner_writer_draft"
    manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
        "citation_verification_rebalance"
    )
    manifest_payload["writeup_outputs"] = {
        "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
        "paper_context_compact_path": str(paths["writeup_inputs_paper_context_path"]),
        "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
        "evidence_index_path": str(paths["writeup_inputs_evidence_index_path"]),
        "figure_inventory_path": str(paths["writeup_inputs_figure_inventory_path"]),
        "table_inventory_path": str(paths["writeup_inputs_table_inventory_path"]),
        "reference_layout_profile_path": str(
            paths["writeup_inputs_reference_layout_profile_path"]
        ),
        "section_packets_dir": str(paths["writeup_inputs_section_packets_dir"]),
        "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
        "citation_planning_bundle_path": str(paths["citation_planning_bundle_path"]),
        "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
        "writer_normalization_bundle_path": str(
            paths["writer_normalization_bundle_path"]
        ),
    }
    manifest_payload["draft_outputs"] = {
        "paper_plan_path": str(paths["paper_plan_path"]),
        "codex_writer_output_path": str(paths["codex_writer_output_path"]),
        "paper_codex_v2_raw_path": str(paths["paper_codex_v2_raw_path"]),
        "paper_codex_v2_path": str(paths["paper_codex_v2_path"]),
        "paper_codex_v2_grounding_path": str(paths["paper_codex_v2_grounding_path"]),
        "writer_normalization_record_path": str(
            paths["writer_normalization_record_path"]
        ),
        "writer_normalization_preview_tex_path": str(
            paths["writer_normalization_preview_tex_path"]
        ),
    }
    manifest_payload["citation_verification_outputs"] = {
        "citation_verification_bundle_path": str(
            paths["citation_verification_bundle_path"]
        ),
        "citation_verification_verdict_path": str(
            paths["citation_verification_verdict_path"]
        ),
        "citation_rebalance_plan_path": str(paths["citation_rebalance_plan_path"]),
    }
    manifest_payload["notes"] = [
        "Partial-development manifest for paper stage V2.",
        "Resume stopped at citation_verification_rebalance; downstream review, promote, compile, page budget, render, and PDF gates remain explicit later subflows.",
    ]
    _write_json(paths["manifest_path"], manifest_payload)

    subflow_notes = [
        "Resume reran citation_verification_rebalance from the frozen normalized draft and candidate set.",
        "Rebalance suggestions remain bounded to add/swap/reorder operations inside the frozen candidate set.",
    ]
    if citation_verification_blocked_reason:
        subflow_notes.append(
            "Blocking Step 10 citation issues halted the resume before content review."
        )
        subflow_status = "blocked"
    elif citation_verification_payloads.get("review_verdict") == "needs_rebalance":
        subflow_notes.append(
            "Citation rebalance issues were materialized without reopening upstream writer or planner state."
        )
        subflow_status = "completed"
    else:
        subflow_notes.append(
            "No citation rebalance actions were required on the frozen normalized draft."
        )
        subflow_status = "completed"

    subflow_states = update_subflow_state(
        subflow_states,
        subflow_id="citation_verification_rebalance",
        status=subflow_status,
        inputs_ready=True,
        outputs_present=True,
        implemented=True,
        notes=subflow_notes,
        output_files=citation_verification_payloads["output_files"],
        started_at=started_at,
        finished_at=utc_now_iso(),
    )
    output_files_by_subflow["citation_verification_rebalance"] = (
        citation_verification_payloads["output_files"]
    )
    _persist_resume_progress(
        paths=paths,
        subflow_states=subflow_states,
        last_subflow_id="citation_verification_rebalance",
        output_files_by_subflow=output_files_by_subflow,
    )
    return (
        subflow_states,
        output_files_by_subflow,
        citation_verification_payloads,
        final_reason,
    )


def resume_paper_stage_v2_from_subflow(
    *,
    goal: str,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
    experiment_id: str,
    experiment_results: dict[str, Any] | None = None,
    final_objective_summary: dict[str, Any] | None = None,
    paper_markdown_path: str | None = None,
    resume_from_subflow: str = "writeup_compile",
) -> dict[str, Any]:
    if not PaperConfig.STAGE_V2_ENABLED:
        raise RuntimeError("paper.stage_v2_enabled is false while stage_impl=multimodal_v2")
    if not PaperConfig.MULTIMODAL_ENABLED:
        raise RuntimeError(
            "paper.multimodal_enabled is false while paper.pipeline_mode=multimodal_only"
        )

    resume_from_subflow = str(resume_from_subflow or "").strip()
    request_payload = normalize_paper_stage_v2_request(
        goal=goal,
        hypothesis=hypothesis,
        domain=domain,
        domain_metadata=domain_metadata,
        experiment_id=experiment_id,
        experiment_results=experiment_results,
        final_objective_summary=final_objective_summary,
        paper_markdown_path=paper_markdown_path,
    )
    paths = build_paper_stage_v2_paths(
        experiment_id=request_payload.get("experiment_id", ""),
        repo_root=REPO_ROOT,
        output_root=PaperConfig.STAGE_V2_OUTPUT_ROOT,
    )
    subflow_states = _load_existing_subflow_states_for_resume(paths)
    _assert_resume_upstream_completed(
        subflow_states=subflow_states,
        resume_from_subflow=resume_from_subflow,
    )
    subflow_states = _invalidate_resume_downstream_subflows(
        subflow_states=subflow_states,
        resume_from_subflow=resume_from_subflow,
    )

    output_files_by_subflow = _existing_materialized_output_files_by_subflow(
        subflow_states
    )
    resume_upstream_subflow_id = _business_subflow_id_before(resume_from_subflow)
    if resume_upstream_subflow_id:
        _persist_resume_progress(
            paths=paths,
            subflow_states=subflow_states,
            last_subflow_id=resume_upstream_subflow_id,
            output_files_by_subflow=output_files_by_subflow,
        )
    current_content_review_patch_contract_path = ""
    current_promote_status = (
        "completed"
        if _subflow_row_by_id(subflow_states, "promote").get("status") == "completed"
        else ""
    )
    current_promote_blocked_reason = ""
    current_page_budget_status = _resume_record_status(
        paths, "page_budget_record_path", "page_budget_status"
    )
    current_page_budget_blocked_reason = _resume_record_status(
        paths, "page_budget_record_path", "blocked_reason"
    )
    current_light_content_review_status = _resume_record_status(
        paths, "light_content_review_verdict_path", "light_content_review_status"
    )
    current_light_content_review_blocked_reason = _resume_record_status(
        paths, "light_content_review_verdict_path", "blocked_reason"
    )
    current_review_blocked_patch_record_path = (
        str(paths["review_blocked_patch_record_path"])
        if Path(paths["review_blocked_patch_record_path"]).exists()
        else ""
    )
    current_review_blocked_patch_contract_path = (
        str(paths["review_blocked_patch_contract_path"])
        if Path(paths["review_blocked_patch_contract_path"]).exists()
        else ""
    )
    current_route_audit_path = (
        str(paths["route_audit_path"]) if Path(paths["route_audit_path"]).exists() else ""
    )
    current_route_audit_status = _resume_record_status(
        paths, "route_audit_path", "route_audit_status"
    )
    current_publish_bundle_path = (
        str(paths["publish_bundle_path"])
        if Path(paths["publish_bundle_path"]).exists()
        else ""
    )
    current_publish_gate_path = (
        str(paths["publish_gate_path"])
        if Path(paths["publish_gate_path"]).exists()
        else ""
    )
    current_gate_decision = _resume_record_status(
        paths, "publish_gate_path", "gate_decision"
    )
    current_publish_blocked_reason = ""
    current_publish_blocking_issue_count = 0
    final_success = False
    final_published = False
    final_reason = PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY

    if resume_from_subflow == "artifact_preparation":
        artifact_preparation_started_at = utc_now_iso()
        try:
            (
                subflow_states,
                output_files_by_subflow,
                _artifact_preparation_payloads,
            ) = _complete_artifact_preparation_subflow(
                paths=paths,
                subflow_states=subflow_states,
                output_files_by_subflow=output_files_by_subflow,
                started_at=artifact_preparation_started_at,
                completion_note_prefix="Resume reran artifact_preparation and validated",
            )
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="artifact_preparation",
                output_files_by_subflow=output_files_by_subflow,
            )
            manifest_payload = _manifest_payload(
                paths=paths,
                request_payload=request_payload,
            )
            final_reason = "paper_stage_v2_resumed_through_artifact_preparation"
            manifest_payload["success"] = False
            manifest_payload["reason"] = final_reason
            manifest_payload["published"] = False
            manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                "artifact_preparation"
            )
            _write_json(paths["manifest_path"], manifest_payload)
        except Exception as exc:
            error_text = str(exc).strip()
            subflow_states, output_files_by_subflow = _mark_artifact_preparation_failed(
                paths=paths,
                subflow_states=subflow_states,
                output_files_by_subflow=output_files_by_subflow,
                started_at=artifact_preparation_started_at,
                error_text=error_text,
            )
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "writeup_input_materialization":
        writeup_inputs_started_at = utc_now_iso()
        try:
            (
                subflow_states,
                output_files_by_subflow,
                _writeup_inputs_payloads,
            ) = _complete_writeup_input_materialization_subflow(
                paths=paths,
                subflow_states=subflow_states,
                output_files_by_subflow=output_files_by_subflow,
                started_at=writeup_inputs_started_at,
                legacy_note_prefix="Resume reran V2-native writeup inputs",
                completion_note_prefix="Resume reran writeup_input_materialization and owns",
            )
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="writeup_input_materialization",
                output_files_by_subflow=output_files_by_subflow,
            )
            manifest_payload = _manifest_payload(
                paths=paths,
                request_payload=request_payload,
            )
            final_reason = "paper_stage_v2_resumed_through_writeup_input_materialization"
            manifest_payload["success"] = False
            manifest_payload["reason"] = final_reason
            manifest_payload["published"] = False
            manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                "writeup_input_materialization"
            )
            _write_json(paths["manifest_path"], manifest_payload)
        except Exception as exc:
            error_text = str(exc).strip()
            subflow_states = _mark_writeup_input_materialization_failed(
                paths=paths,
                subflow_states=subflow_states,
                started_at=writeup_inputs_started_at,
                error_text=error_text,
            )
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "codex_planner":
        planner_started_at = utc_now_iso()
        try:
            (
                subflow_states,
                output_files_by_subflow,
                _planner_payloads,
            ) = _complete_codex_planner_subflow(
                paths=paths,
                request_payload=request_payload,
                subflow_states=subflow_states,
                output_files_by_subflow=output_files_by_subflow,
                started_at=planner_started_at,
                completion_note_prefix="Resume reran codex_planner and materialized real paper plan and planner raw/normalized audit artifacts.",
            )
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="codex_planner",
                output_files_by_subflow=output_files_by_subflow,
            )
            final_reason = "paper_stage_v2_resumed_through_codex_planner"
            manifest_payload = _manifest_payload(
                paths=paths,
                request_payload=request_payload,
            )
            manifest_payload["success"] = False
            manifest_payload["reason"] = final_reason
            manifest_payload["published"] = False
            manifest_payload["implemented"] = False
            manifest_payload["status"] = "partial_development"
            manifest_payload["paper_source_mode"] = "v2_planner_only"
            manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                "codex_planner"
            )
            manifest_payload["planner_outputs"] = {
                "paper_plan_path": str(paths["paper_plan_path"]),
                "codex_planner_raw_output_path": str(
                    paths["codex_planner_raw_output_path"]
                ),
                "codex_planner_output_path": str(paths["codex_planner_output_path"]),
            }
            manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at codex_planner; citation planning and writer draft remain explicit later subflows.",
            ]
            _write_json(paths["manifest_path"], manifest_payload)
        except Exception as exc:
            error_text = str(exc).strip()
            if not isinstance(exc, _CodexPlannerStageBlocked):
                preserved_outputs = (
                    list(_planner_payloads.get("output_files", []))
                    if "_planner_payloads" in locals()
                    else []
                )
                subflow_states = _mark_codex_planner_failed(
                    subflow_states=subflow_states,
                    started_at=planner_started_at,
                    error_text=error_text,
                    preserved_outputs=preserved_outputs,
                )
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "citation_planning":
        citation_planning_started_at = utc_now_iso()
        try:
            (
                subflow_states,
                output_files_by_subflow,
                _citation_planning_payloads,
            ) = _complete_citation_planning_subflow(
                paths=paths,
                request_payload=request_payload,
                subflow_states=subflow_states,
                output_files_by_subflow=output_files_by_subflow,
                started_at=citation_planning_started_at,
                completion_note_prefix="Resume reran citation_planning and materialized a frozen citation_candidate_set and writer_draft_bundle.",
            )
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="citation_planning",
                output_files_by_subflow=output_files_by_subflow,
            )
            final_reason = "paper_stage_v2_resumed_through_citation_planning"
            manifest_payload = _manifest_payload(
                paths=paths,
                request_payload=request_payload,
            )
            manifest_payload["success"] = False
            manifest_payload["reason"] = final_reason
            manifest_payload["published"] = False
            manifest_payload["implemented"] = False
            manifest_payload["status"] = "partial_development"
            manifest_payload["paper_source_mode"] = "v2_planner_citation_ready"
            manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                "citation_planning"
            )
            manifest_payload["planner_outputs"] = {
                "paper_plan_path": str(paths["paper_plan_path"]),
                "codex_planner_raw_output_path": str(
                    paths["codex_planner_raw_output_path"]
                ),
                "codex_planner_output_path": str(paths["codex_planner_output_path"]),
            }
            manifest_payload["citation_outputs"] = {
                "citation_candidate_set_path": str(paths["citation_candidate_set_path"]),
                "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
            }
            manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at citation_planning; writer draft remains an explicit later subflow.",
            ]
            _write_json(paths["manifest_path"], manifest_payload)
        except Exception as exc:
            error_text = str(exc).strip()
            subflow_states = _mark_citation_planning_failed(
                paths=paths,
                subflow_states=subflow_states,
                output_files_by_subflow=output_files_by_subflow,
                started_at=citation_planning_started_at,
                error_text=error_text,
            )
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "codex_writer_draft":
        writer_started_at = utc_now_iso()
        try:
            (
                subflow_states,
                output_files_by_subflow,
                _writer_payloads,
            ) = _complete_codex_writer_draft_subflow(
                paths=paths,
                request_payload=request_payload,
                subflow_states=subflow_states,
                output_files_by_subflow=output_files_by_subflow,
                started_at=writer_started_at,
                completion_note_prefix="Resume reran codex_writer_draft and materialized raw writer output from frozen planner and citation inputs.",
            )
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="codex_writer_draft",
                output_files_by_subflow=output_files_by_subflow,
            )
            final_reason = "paper_stage_v2_resumed_through_codex_writer_draft"
            manifest_payload = _manifest_payload(
                paths=paths,
                request_payload=request_payload,
            )
            manifest_payload["success"] = False
            manifest_payload["reason"] = final_reason
            manifest_payload["published"] = False
            manifest_payload["implemented"] = False
            manifest_payload["status"] = "partial_development"
            manifest_payload["paper_source_mode"] = "v2_planner_citation_ready"
            manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                "codex_writer_draft"
            )
            manifest_payload["planner_outputs"] = {
                "paper_plan_path": str(paths["paper_plan_path"]),
                "codex_planner_raw_output_path": str(
                    paths["codex_planner_raw_output_path"]
                ),
                "codex_planner_output_path": str(paths["codex_planner_output_path"]),
            }
            manifest_payload["citation_outputs"] = {
                "citation_candidate_set_path": str(paths["citation_candidate_set_path"]),
                "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
            }
            manifest_payload["writer_outputs"] = {
                "codex_writer_output_path": str(paths["codex_writer_output_path"]),
                "paper_codex_v2_raw_path": str(paths["paper_codex_v2_raw_path"]),
            }
            manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at codex_writer_draft; writer_normalization_hydration remains an explicit later subflow.",
            ]
            _write_json(paths["manifest_path"], manifest_payload)
        except Exception as exc:
            error_text = str(exc).strip()
            subflow_states = _mark_codex_writer_draft_failed(
                paths=paths,
                subflow_states=subflow_states,
                output_files_by_subflow=output_files_by_subflow,
                started_at=writer_started_at,
                error_text=error_text,
            )
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "writer_normalization_hydration":
        writer_normalization_started_at = utc_now_iso()
        try:
            (
                subflow_states,
                output_files_by_subflow,
                _writer_normalization_payloads,
            ) = _complete_writer_normalization_hydration_subflow(
                paths=paths,
                request_payload=request_payload,
                subflow_states=subflow_states,
                output_files_by_subflow=output_files_by_subflow,
                started_at=writer_normalization_started_at,
                completion_note_prefix="Resume reran writer_normalization_hydration and materialized the canonical review draft from frozen raw writer output.",
            )
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="writer_normalization_hydration",
                output_files_by_subflow=output_files_by_subflow,
            )
            final_reason = "paper_stage_v2_resumed_through_writer_normalization_hydration"
            manifest_payload = _manifest_payload(
                paths=paths,
                request_payload=request_payload,
            )
            manifest_payload["success"] = False
            manifest_payload["reason"] = final_reason
            manifest_payload["published"] = False
            manifest_payload["implemented"] = False
            manifest_payload["status"] = "partial_development"
            manifest_payload["paper_path"] = str(paths["paper_codex_v2_path"])
            manifest_payload["paper_source_mode"] = "v2_planner_writer_draft"
            manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                "writer_normalization_hydration"
            )
            manifest_payload["draft_outputs"] = {
                "codex_writer_output_path": str(paths["codex_writer_output_path"]),
                "paper_codex_v2_raw_path": str(paths["paper_codex_v2_raw_path"]),
                "paper_codex_v2_path": str(paths["paper_codex_v2_path"]),
                "paper_codex_v2_grounding_path": str(
                    paths["paper_codex_v2_grounding_path"]
                ),
                "writer_normalization_record_path": str(
                    paths["writer_normalization_record_path"]
                ),
                "writer_normalization_preview_tex_path": str(
                    paths["writer_normalization_preview_tex_path"]
                ),
            }
            manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at writer_normalization_hydration; citation verification remains an explicit later subflow.",
            ]
            _write_json(paths["manifest_path"], manifest_payload)
        except Exception as exc:
            error_text = str(exc).strip()
            subflow_states = _mark_writer_normalization_hydration_failed(
                paths=paths,
                subflow_states=subflow_states,
                output_files_by_subflow=output_files_by_subflow,
                started_at=writer_normalization_started_at,
                error_text=error_text,
            )
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "citation_verification_rebalance":
        citation_verification_started_at = utc_now_iso()
        try:
            (
                subflow_states,
                output_files_by_subflow,
                _citation_verification_payloads,
                final_reason,
            ) = _complete_citation_verification_rebalance_subflow_for_resume(
                paths=paths,
                request_payload=request_payload,
                subflow_states=subflow_states,
                output_files_by_subflow=output_files_by_subflow,
                started_at=citation_verification_started_at,
            )
            final_success = False
            final_published = False
        except Exception as exc:
            error_text = str(exc).strip()
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="citation_verification_rebalance",
                status="failed",
                inputs_ready=_citation_verification_failure_inputs_ready(error_text),
                outputs_present=False,
                implemented=True,
                notes=[
                    "citation_verification_rebalance resume failed before completion: "
                    + error_text,
                ],
                output_files=[],
                started_at=citation_verification_started_at,
                finished_at=utc_now_iso(),
            )
            failed_citation_verification_io_contract = (
                _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through("writer_normalization_hydration")
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="writer_normalization_hydration",
                        output_files_by_subflow=output_files_by_subflow,
                    ),
                )
            )
            _write_json(paths["io_contract_path"], failed_citation_verification_io_contract)
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "content_review_full":
        content_review_full_started_at = utc_now_iso()
        try:
            content_review_full_payloads = run_content_review_full(paths=paths)
            if not content_review_full_payloads.get(
                "completion_contract_satisfied", False
            ):
                raise RuntimeError("content_review_full completion contract unsatisfied")
            final_reason = "paper_stage_v2_resumed_through_content_review_full"
            manifest_payload = _manifest_payload(
                paths=paths,
                request_payload=request_payload,
            )
            manifest_payload["success"] = False
            manifest_payload["reason"] = final_reason
            manifest_payload["published"] = False
            manifest_payload["implemented"] = False
            manifest_payload["status"] = "partial_development"
            manifest_payload["paper_path"] = str(paths["paper_codex_v2_path"])
            manifest_payload["paper_source_mode"] = "v2_planner_writer_draft"
            manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                "content_review_full"
            )
            manifest_payload["writeup_outputs"] = {
                "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
                "paper_context_compact_path": str(
                    paths["writeup_inputs_paper_context_path"]
                ),
                "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
                "evidence_index_path": str(paths["writeup_inputs_evidence_index_path"]),
                "figure_inventory_path": str(
                    paths["writeup_inputs_figure_inventory_path"]
                ),
                "table_inventory_path": str(
                    paths["writeup_inputs_table_inventory_path"]
                ),
                "reference_layout_profile_path": str(
                    paths["writeup_inputs_reference_layout_profile_path"]
                ),
                "section_packets_dir": str(paths["writeup_inputs_section_packets_dir"]),
                "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
                "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
                "writer_normalization_bundle_path": str(
                    paths["writer_normalization_bundle_path"]
                ),
            }
            manifest_payload["draft_outputs"] = {
                "paper_plan_path": str(paths["paper_plan_path"]),
                "codex_writer_output_path": str(paths["codex_writer_output_path"]),
                "paper_codex_v2_raw_path": str(paths["paper_codex_v2_raw_path"]),
                "paper_codex_v2_path": str(paths["paper_codex_v2_path"]),
                "paper_codex_v2_grounding_path": str(
                    paths["paper_codex_v2_grounding_path"]
                ),
                "writer_normalization_record_path": str(
                    paths["writer_normalization_record_path"]
                ),
                "writer_normalization_preview_tex_path": str(
                    paths["writer_normalization_preview_tex_path"]
                ),
            }
            manifest_payload["citation_verification_outputs"] = {
                "citation_verification_bundle_path": str(
                    paths["citation_verification_bundle_path"]
                ),
                "citation_verification_verdict_path": str(
                    paths["citation_verification_verdict_path"]
                ),
                "citation_rebalance_plan_path": str(
                    paths["citation_rebalance_plan_path"]
                ),
            }
            manifest_payload["content_review_outputs"] = {
                "content_review_full_bundle_path": str(
                    paths["content_review_full_bundle_path"]
                ),
                "content_review_verdict_path": str(
                    paths["content_review_verdict_path"]
                ),
                "content_review_issue_packet_path": str(
                    paths["content_review_issue_packet_path"]
                ),
                "content_review_patch_contract_path": "",
            }
            manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at content_review_full; content_review_patch_loop, promote, compile, page budget, render, and PDF gates remain explicit later subflows.",
            ]
            _write_json(paths["manifest_path"], manifest_payload)
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="content_review_full",
                status="completed",
                inputs_ready=True,
                outputs_present=True,
                implemented=True,
                notes=[
                    "Resume reran Step 11 full content review and materialized the canonical verdict plus actionable issue packet.",
                    "Resume stopped before content_review_patch_loop and did not promote or compile the draft.",
                ],
                output_files=content_review_full_payloads["output_files"],
                started_at=content_review_full_started_at,
                finished_at=utc_now_iso(),
            )
            output_files_by_subflow["content_review_full"] = (
                content_review_full_payloads["output_files"]
            )
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="content_review_full",
                output_files_by_subflow=output_files_by_subflow,
            )
            final_success = False
            final_published = False
        except Exception as exc:
            error_text = str(exc).strip()
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="content_review_full",
                status="failed",
                inputs_ready=_content_review_failure_inputs_ready(error_text),
                outputs_present=False,
                implemented=True,
                notes=[
                    "content_review_full resume failed before completion: "
                    + error_text,
                ],
                output_files=[],
                started_at=content_review_full_started_at,
                finished_at=utc_now_iso(),
            )
            failed_content_review_io_contract = _build_io_contract_with_governance(
                paths,
                implemented_subflow_ids=set(
                    _business_subflow_ids_through("citation_verification_rebalance")
                ),
                materialized_output_files=_materialized_output_files_through(
                    last_subflow_id="citation_verification_rebalance",
                    output_files_by_subflow=output_files_by_subflow,
                ),
            )
            _write_json(paths["io_contract_path"], failed_content_review_io_contract)
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "content_review_patch_loop":
        content_review_patch_started_at = utc_now_iso()
        try:
            content_review_patch_payloads = run_content_review_patch_loop(paths=paths)
            if not content_review_patch_payloads.get(
                "completion_contract_satisfied", False
            ):
                raise RuntimeError(
                    "content_review_patch_loop completion contract unsatisfied"
                )
            patch_loop_status = str(
                content_review_patch_payloads.get("patch_loop_status", "") or ""
            ).strip() or (
                "passed"
                if not content_review_patch_payloads.get("patch_required", False)
                else "blocked"
            )
            current_content_review_patch_contract_path = str(
                content_review_patch_payloads.get("review_patch_contract_path", "")
                or ""
            )
            final_reason = (
                "paper_stage_v2_resumed_through_content_review_patch_loop"
                if patch_loop_status == "passed"
                else (
                    f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: "
                    "content_review_patch_loop_"
                    + patch_loop_status
                    + (
                        ":"
                        + str(
                            content_review_patch_payloads.get("blocked_reason", "")
                            or ""
                        ).strip()
                        if str(
                            content_review_patch_payloads.get("blocked_reason", "")
                            or ""
                        ).strip()
                        else ""
                    )
                )
            )
            manifest_payload = _manifest_payload(
                paths=paths,
                request_payload=request_payload,
            )
            manifest_payload["success"] = False
            manifest_payload["reason"] = final_reason
            manifest_payload["published"] = False
            manifest_payload["implemented"] = False
            manifest_payload["status"] = "partial_development"
            manifest_payload["paper_path"] = str(paths["paper_codex_v2_path"])
            manifest_payload["paper_source_mode"] = "v2_planner_writer_draft"
            manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                "content_review_patch_loop"
            )
            manifest_payload["writeup_outputs"] = {
                "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
                "paper_context_compact_path": str(
                    paths["writeup_inputs_paper_context_path"]
                ),
                "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
                "evidence_index_path": str(paths["writeup_inputs_evidence_index_path"]),
                "figure_inventory_path": str(
                    paths["writeup_inputs_figure_inventory_path"]
                ),
                "table_inventory_path": str(
                    paths["writeup_inputs_table_inventory_path"]
                ),
                "reference_layout_profile_path": str(
                    paths["writeup_inputs_reference_layout_profile_path"]
                ),
                "section_packets_dir": str(paths["writeup_inputs_section_packets_dir"]),
                "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
                "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
                "writer_normalization_bundle_path": str(
                    paths["writer_normalization_bundle_path"]
                ),
            }
            manifest_payload["draft_outputs"] = {
                "paper_plan_path": str(paths["paper_plan_path"]),
                "codex_writer_output_path": str(paths["codex_writer_output_path"]),
                "paper_codex_v2_raw_path": str(paths["paper_codex_v2_raw_path"]),
                "paper_codex_v2_path": str(paths["paper_codex_v2_path"]),
                "paper_codex_v2_grounding_path": str(
                    paths["paper_codex_v2_grounding_path"]
                ),
                "writer_normalization_record_path": str(
                    paths["writer_normalization_record_path"]
                ),
                "writer_normalization_preview_tex_path": str(
                    paths["writer_normalization_preview_tex_path"]
                ),
            }
            manifest_payload["citation_verification_outputs"] = {
                "citation_verification_bundle_path": str(
                    paths["citation_verification_bundle_path"]
                ),
                "citation_verification_verdict_path": str(
                    paths["citation_verification_verdict_path"]
                ),
                "citation_rebalance_plan_path": str(
                    paths["citation_rebalance_plan_path"]
                ),
            }
            manifest_payload["content_review_outputs"] = {
                "content_review_full_bundle_path": str(
                    paths["content_review_full_bundle_path"]
                ),
                "content_review_bundle_path": str(paths["content_review_bundle_path"]),
                "content_review_verdict_path": str(
                    paths["content_review_verdict_path"]
                ),
                "content_review_issue_packet_path": str(
                    paths["content_review_issue_packet_path"]
                ),
                "content_review_patch_contract_path": (
                    current_content_review_patch_contract_path
                ),
            }
            manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at content_review_patch_loop; promote, compile, page budget, render, and PDF gates remain explicit later subflows.",
            ]
            _write_json(paths["manifest_path"], manifest_payload)
            subflow_notes = [
                "Resume reran Step 12 bounded content-review patch loop from the explicit Step 11 verdict and issue packet.",
                "Resume stopped before promote and did not compile the draft.",
            ]
            if patch_loop_status == "passed":
                subflow_notes.append(
                    "Step 12 reached a passing content-review state before downstream gates."
                )
            else:
                subflow_notes.append(
                    "Residual content-review issues kept downstream gates closed."
                )
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="content_review_patch_loop",
                status="completed" if patch_loop_status == "passed" else "blocked",
                inputs_ready=True,
                outputs_present=True,
                implemented=True,
                notes=subflow_notes,
                output_files=content_review_patch_payloads["output_files"],
                started_at=content_review_patch_started_at,
                finished_at=utc_now_iso(),
            )
            output_files_by_subflow["content_review_patch_loop"] = (
                content_review_patch_payloads["output_files"]
            )
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="content_review_patch_loop",
                output_files_by_subflow=output_files_by_subflow,
            )
            final_success = False
            final_published = False
        except Exception as exc:
            error_text = str(exc).strip()
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="content_review_patch_loop",
                status="failed",
                inputs_ready=_content_review_patch_loop_failure_inputs_ready(
                    error_text
                ),
                outputs_present=False,
                implemented=True,
                notes=[
                    "content_review_patch_loop resume failed before completion: "
                    + error_text,
                ],
                output_files=[],
                started_at=content_review_patch_started_at,
                finished_at=utc_now_iso(),
            )
            failed_content_review_patch_io_contract = _build_io_contract_with_governance(
                paths,
                implemented_subflow_ids=set(
                    _business_subflow_ids_through("content_review_full")
                ),
                materialized_output_files=_materialized_output_files_through(
                    last_subflow_id="content_review_full",
                    output_files_by_subflow=output_files_by_subflow,
                ),
            )
            _write_json(paths["io_contract_path"], failed_content_review_patch_io_contract)
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "promote":
        if _citation_verification_refresh_required_for_promote(paths):
            refreshed_citation_verification_started_at = utc_now_iso()
            try:
                refreshed_citation_verification_payloads = (
                    run_citation_verification_rebalance(paths=paths)
                )
                if not refreshed_citation_verification_payloads.get(
                    "completion_contract_satisfied", False
                ):
                    raise RuntimeError(
                        "citation_verification_rebalance refresh before promote completion contract unsatisfied"
                    )
                refreshed_blocking_issue_count = int(
                    refreshed_citation_verification_payloads.get(
                        "blocking_issue_count", 0
                    )
                    or 0
                )
                refreshed_citation_status = (
                    "blocked" if refreshed_blocking_issue_count > 0 else "completed"
                )
                refreshed_citation_notes = [
                    "Citation verification lineage was refreshed before promote because the current reviewable draft lineage differed from the recorded citation verdict.",
                    "The refresh revalidated the current normalized draft, grounding, normalization record, paper plan, and frozen candidate set before canonical promotion.",
                ]
                if refreshed_blocking_issue_count > 0:
                    refreshed_citation_notes.append(
                        "Pre-promote citation verification found blocking issues and kept promote closed."
                    )
                else:
                    refreshed_citation_notes.append(
                        "Pre-promote citation verification remained satisfied after the content repair round."
                    )
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="citation_verification_rebalance",
                    status=refreshed_citation_status,
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=refreshed_citation_notes,
                    output_files=refreshed_citation_verification_payloads[
                        "output_files"
                    ],
                    started_at=refreshed_citation_verification_started_at,
                    finished_at=utc_now_iso(),
                )
                output_files_by_subflow["citation_verification_rebalance"] = (
                    refreshed_citation_verification_payloads["output_files"]
                )
                refreshed_citation_io_contract = _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through("content_review_patch_loop")
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="content_review_patch_loop",
                        output_files_by_subflow=output_files_by_subflow,
                    ),
                )
                _write_json(paths["io_contract_path"], refreshed_citation_io_contract)
                if refreshed_blocking_issue_count > 0:
                    final_reason = (
                        f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: "
                        "citation_verification_blocking_issues_before_promote"
                    )
                    status_payload, _ = _persist_resume_terminal(
                        paths=paths,
                        request_payload=request_payload,
                        subflow_states=subflow_states,
                        final_success=False,
                        final_published=False,
                        final_reason=final_reason,
                        current_content_review_patch_contract_path=current_content_review_patch_contract_path,
                        current_promote_status=current_promote_status,
                        current_promote_blocked_reason=current_promote_blocked_reason,
                        current_page_budget_status=current_page_budget_status,
                        current_page_budget_blocked_reason=current_page_budget_blocked_reason,
                        current_light_content_review_status=current_light_content_review_status,
                        current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
                        current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
                        current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
                        current_route_audit_path=current_route_audit_path,
                        current_route_audit_status=current_route_audit_status,
                        current_publish_bundle_path=current_publish_bundle_path,
                        current_publish_gate_path=current_publish_gate_path,
                        current_gate_decision=current_gate_decision,
                        current_publish_blocked_reason=current_publish_blocked_reason,
                        current_publish_blocking_issue_count=current_publish_blocking_issue_count,
                    )
                    return _result_payload(
                        paths=paths,
                        status_payload=status_payload,
                        reason=final_reason,
                        success=False,
                        published=False,
                        content_review_patch_contract_path=current_content_review_patch_contract_path,
                        review_blocked_patch_record_path=current_review_blocked_patch_record_path,
                        review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
                    )
            except Exception as exc:
                refreshed_error_text = str(exc).strip()
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="citation_verification_rebalance",
                    status="failed",
                    inputs_ready=_citation_verification_failure_inputs_ready(
                        refreshed_error_text
                    ),
                    outputs_present=False,
                    implemented=True,
                    notes=[
                        "citation_verification_rebalance refresh before promote failed before completion: "
                        + refreshed_error_text,
                    ],
                    output_files=[],
                    started_at=refreshed_citation_verification_started_at,
                    finished_at=utc_now_iso(),
                )
                output_files_by_subflow["citation_verification_rebalance"] = []
                failed_refreshed_citation_io_contract = _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through("content_review_patch_loop")
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="content_review_patch_loop",
                        output_files_by_subflow=output_files_by_subflow,
                    ),
                )
                _write_json(
                    paths["io_contract_path"],
                    failed_refreshed_citation_io_contract,
                )
                final_reason = (
                    f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: "
                    + refreshed_error_text
                )
                status_payload, _ = _persist_resume_terminal(
                    paths=paths,
                    request_payload=request_payload,
                    subflow_states=subflow_states,
                    final_success=False,
                    final_published=False,
                    final_reason=final_reason,
                    current_content_review_patch_contract_path=current_content_review_patch_contract_path,
                    current_promote_status=current_promote_status,
                    current_promote_blocked_reason=current_promote_blocked_reason,
                    current_page_budget_status=current_page_budget_status,
                    current_page_budget_blocked_reason=current_page_budget_blocked_reason,
                    current_light_content_review_status=current_light_content_review_status,
                    current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
                    current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
                    current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
                    current_route_audit_path=current_route_audit_path,
                    current_route_audit_status=current_route_audit_status,
                    current_publish_bundle_path=current_publish_bundle_path,
                    current_publish_gate_path=current_publish_gate_path,
                    current_gate_decision=current_gate_decision,
                    current_publish_blocked_reason=current_publish_blocked_reason,
                    current_publish_blocking_issue_count=current_publish_blocking_issue_count,
                )
                return _result_payload(
                    paths=paths,
                    status_payload=status_payload,
                    reason=final_reason,
                    success=False,
                    published=False,
                    content_review_patch_contract_path=current_content_review_patch_contract_path,
                    review_blocked_patch_record_path=current_review_blocked_patch_record_path,
                    review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
                )
        promote_started_at = utc_now_iso()
        current_promote_record_path = ""
        try:
            promote_payloads = run_promote(paths=paths)
            promote_status = str(
                promote_payloads.get("promote_status", "") or ""
            ).strip()
            if promote_status == "completed":
                if not promote_payloads.get("completion_contract_satisfied", False):
                    raise RuntimeError("promote completion contract unsatisfied")
                current_promote_status = "completed"
                current_promote_blocked_reason = ""
                current_promote_record_path = str(
                    promote_payloads.get("promote_record_path", "") or ""
                )
                final_reason = "paper_stage_v2_resumed_through_promote"
                paper_source_mode = "v2_promoted_canonical_paper"
                paper_path = str(paths["paper_path"])
                promote_output_files = list(promote_payloads["output_files"])
                promote_outputs_present = True
                promote_subflow_status = "completed"
                promote_notes = [
                    "Resume reran promote from pass-reviewed V2 draft and canonical review outputs.",
                    "Resume stopped before writeup_compile and did not enter page, render, PDF, or publish gates.",
                ]
                output_files_by_subflow["promote"] = promote_output_files
            else:
                current_promote_status = "blocked"
                current_promote_blocked_reason = str(
                    promote_payloads.get("blocked_reason", "") or "promote_gate_blocked"
                ).strip()
                current_promote_record_path = ""
                final_reason = (
                    f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: "
                    "promote_blocked:"
                    + current_promote_blocked_reason
                )
                paper_source_mode = "v2_planner_writer_draft"
                paper_path = str(paths["paper_codex_v2_path"])
                promote_output_files = []
                promote_outputs_present = False
                promote_subflow_status = "blocked"
                promote_notes = [
                    "Resume reran promote but the canonicalization gate remained blocked.",
                    "Resume stopped before writeup_compile and left downstream gates closed.",
                    "paper.md remains unpromoted because "
                    + current_promote_blocked_reason
                    + ".",
                ]
                output_files_by_subflow["promote"] = []
            manifest_payload = _manifest_payload(
                paths=paths,
                request_payload=request_payload,
            )
            manifest_payload["success"] = False
            manifest_payload["reason"] = final_reason
            manifest_payload["published"] = False
            manifest_payload["implemented"] = False
            manifest_payload["status"] = "partial_development"
            manifest_payload["paper_path"] = paper_path
            manifest_payload["paper_source_mode"] = paper_source_mode
            manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                "promote"
            )
            manifest_payload["writeup_outputs"] = {
                "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
                "paper_context_compact_path": str(
                    paths["writeup_inputs_paper_context_path"]
                ),
                "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
                "evidence_index_path": str(paths["writeup_inputs_evidence_index_path"]),
                "figure_inventory_path": str(
                    paths["writeup_inputs_figure_inventory_path"]
                ),
                "table_inventory_path": str(
                    paths["writeup_inputs_table_inventory_path"]
                ),
                "reference_layout_profile_path": str(
                    paths["writeup_inputs_reference_layout_profile_path"]
                ),
                "section_packets_dir": str(paths["writeup_inputs_section_packets_dir"]),
                "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
                "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
                "writer_normalization_bundle_path": str(
                    paths["writer_normalization_bundle_path"]
                ),
            }
            manifest_payload["draft_outputs"] = {
                "paper_plan_path": str(paths["paper_plan_path"]),
                "codex_writer_output_path": str(paths["codex_writer_output_path"]),
                "paper_codex_v2_raw_path": str(paths["paper_codex_v2_raw_path"]),
                "paper_codex_v2_path": str(paths["paper_codex_v2_path"]),
                "paper_codex_v2_grounding_path": str(
                    paths["paper_codex_v2_grounding_path"]
                ),
                "writer_normalization_record_path": str(
                    paths["writer_normalization_record_path"]
                ),
                "writer_normalization_preview_tex_path": str(
                    paths["writer_normalization_preview_tex_path"]
                ),
            }
            manifest_payload["citation_verification_outputs"] = {
                "citation_verification_bundle_path": str(
                    paths["citation_verification_bundle_path"]
                ),
                "citation_verification_verdict_path": str(
                    paths["citation_verification_verdict_path"]
                ),
                "citation_rebalance_plan_path": str(
                    paths["citation_rebalance_plan_path"]
                ),
            }
            manifest_payload["content_review_outputs"] = {
                "content_review_full_bundle_path": str(
                    paths["content_review_full_bundle_path"]
                ),
                "content_review_bundle_path": str(paths["content_review_bundle_path"]),
                "content_review_verdict_path": str(
                    paths["content_review_verdict_path"]
                ),
                "content_review_issue_packet_path": str(
                    paths["content_review_issue_packet_path"]
                ),
                "content_review_patch_contract_path": (
                    current_content_review_patch_contract_path
                ),
            }
            manifest_payload["promote_outputs"] = _promote_outputs_payload(
                paths=paths,
                promote_status=current_promote_status,
                blocked_reason=current_promote_blocked_reason,
                promote_record_path=current_promote_record_path,
            )
            manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at promote; compile, page budget, render, PDF, and publish gates remain explicit later subflows.",
            ]
            _write_json(paths["manifest_path"], manifest_payload)
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="promote",
                status=promote_subflow_status,
                inputs_ready=True,
                outputs_present=promote_outputs_present,
                implemented=True,
                notes=promote_notes,
                output_files=promote_output_files,
                started_at=promote_started_at,
                finished_at=utc_now_iso(),
            )
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="promote",
                output_files_by_subflow=output_files_by_subflow,
            )
            final_success = False
            final_published = False
        except Exception as exc:
            error_text = str(exc).strip()
            current_promote_status = "failed"
            current_promote_blocked_reason = ""
            current_promote_record_path = ""
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="promote",
                status="failed",
                inputs_ready=_promote_failure_inputs_ready(error_text),
                outputs_present=False,
                implemented=True,
                notes=[
                    "promote resume failed before completion: " + error_text,
                ],
                output_files=[],
                started_at=promote_started_at,
                finished_at=utc_now_iso(),
            )
            output_files_by_subflow["promote"] = []
            failed_promote_io_contract = _build_io_contract_with_governance(
                paths,
                implemented_subflow_ids=set(_business_subflow_ids_through("promote")),
                materialized_output_files=_materialized_output_files_through(
                    last_subflow_id="promote",
                    output_files_by_subflow=output_files_by_subflow,
                ),
            )
            _write_json(paths["io_contract_path"], failed_promote_io_contract)
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "writeup_compile":
        compile_started_at = utc_now_iso()
        try:
            materialize_compile_bundle(paths=paths)
            compile_payloads = run_writeup_compile(paths=paths)
            if not compile_payloads.get("completion_contract_satisfied", False):
                raise RuntimeError("writeup_compile completion contract unsatisfied")
            compile_output_files = [
                str(path)
                for path in compile_payloads.get("output_files", [])
                if str(path or "").strip()
            ]
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="writeup_compile",
                status="completed",
                inputs_ready=True,
                outputs_present=True,
                implemented=True,
                notes=[
                    "Resume reran compile from promoted canonical paper.md and refreshed canonical compile outputs.",
                    "Resume stopped before page_budget_adjustment_loop and did not enter page, render, PDF review, or publish gates.",
                ],
                output_files=compile_output_files,
                started_at=compile_started_at,
                finished_at=utc_now_iso(),
            )
            output_files_by_subflow["writeup_compile"] = compile_output_files
            final_reason = "paper_stage_v2_resumed_through_writeup_compile"
            final_success = False
            final_published = False

            try:
                loaded_manifest = json.loads(
                    paths["manifest_path"].read_text(encoding="utf-8")
                )
            except Exception:
                loaded_manifest = {}
            compile_manifest_payload = (
                dict(loaded_manifest)
                if isinstance(loaded_manifest, dict)
                else _manifest_payload(paths=paths, request_payload=request_payload)
            )
            compile_manifest_payload["success"] = False
            compile_manifest_payload["reason"] = final_reason
            compile_manifest_payload["published"] = False
            compile_manifest_payload["implemented"] = False
            compile_manifest_payload["status"] = "partial_development"
            compile_manifest_payload["paper_path"] = str(paths["paper_path"])
            compile_manifest_payload["pdf_path"] = str(paths["pdf_path"])
            compile_manifest_payload["paper_source_mode"] = "v2_compiled"
            compile_manifest_payload["implemented_subflows"] = (
                _business_subflow_ids_through("writeup_compile")
            )
            compile_manifest_payload.setdefault(
                "promote_outputs",
                _promote_outputs_payload(
                    paths=paths,
                    promote_status="completed",
                    promote_record_path=str(paths["promote_record_path"])
                    if paths["promote_record_path"].exists()
                    else "",
                ),
            )
            compile_manifest_payload["compile_outputs"] = {
                "compile_bundle_path": str(paths["compile_bundle_path"]),
                "compile_record_path": str(paths["compile_record_path"]),
                "pdf_path": str(paths["pdf_path"]),
                "paper_tex_path": str(paths["paper_tex_path"])
                if paths["paper_tex_path"].exists()
                else "",
            }
            for stale_downstream_key in (
                "page_budget_outputs",
                "light_content_review_outputs",
                "render_outputs",
                "pdf_review_outputs",
                "review_blocked_patch_outputs",
                "route_audit_outputs",
                "publish_outputs",
            ):
                compile_manifest_payload.pop(stale_downstream_key, None)
            compile_manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at writeup_compile; page budget, render, PDF review, and publish gates remain explicit later subflows.",
            ]
            _write_json(paths["manifest_path"], compile_manifest_payload)
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="writeup_compile",
                output_files_by_subflow=output_files_by_subflow,
            )
        except Exception as exc:
            error_text = str(exc).strip() + _cleanup_compile_after_failure(paths=paths)
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="writeup_compile",
                status="failed",
                inputs_ready=_compile_failure_inputs_ready(error_text),
                outputs_present=False,
                implemented=True,
                notes=["writeup_compile resume failed before completion: " + error_text],
                output_files=[],
                started_at=compile_started_at,
                finished_at=utc_now_iso(),
            )
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False

        current_page_budget_status = ""
        current_page_budget_blocked_reason = ""
        current_light_content_review_status = ""
        current_light_content_review_blocked_reason = ""
        current_review_blocked_patch_record_path = ""
        current_review_blocked_patch_contract_path = ""
        current_route_audit_path = ""
        current_route_audit_status = ""
        current_publish_bundle_path = ""
        current_publish_gate_path = ""
        current_gate_decision = ""
        current_publish_blocked_reason = ""
        current_publish_blocking_issue_count = 0
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "page_budget_adjustment_loop":
        page_budget_started_at = utc_now_iso()
        try:
            materialize_page_budget_bundle(paths=paths)
            page_budget_payloads = run_page_budget_adjustment_loop(paths=paths)
            if not page_budget_payloads.get("completion_contract_satisfied", False):
                raise RuntimeError(
                    "page_budget_adjustment_loop completion contract unsatisfied"
                )
            current_page_budget_status = str(
                page_budget_payloads.get("page_budget_status", "") or ""
            )
            current_page_budget_blocked_reason = str(
                page_budget_payloads.get("blocked_reason", "") or ""
            )
            page_budget_output_files = [
                str(path)
                for path in page_budget_payloads.get("output_files", [])
                if str(path or "").strip()
            ]
            page_budget_notes = [
                "Resume reran page-budget adjustment from canonical compile outputs.",
                "Resume stopped before light_content_review and did not enter render, PDF review, or publish gates.",
            ]
            if current_page_budget_status == "completed":
                page_budget_notes.append(
                    "The page-budget gate is satisfied for the compiled PDF."
                )
                final_reason = "paper_stage_v2_resumed_through_page_budget_adjustment_loop"
            else:
                page_budget_notes.append(
                    "The page-budget gate remains blocked; downstream review gates remain closed."
                )
                final_reason = (
                    current_page_budget_blocked_reason
                    or "page_budget_adjustment_loop_blocked"
                )
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="page_budget_adjustment_loop",
                status=current_page_budget_status or "blocked",
                inputs_ready=True,
                outputs_present=True,
                implemented=True,
                notes=page_budget_notes,
                output_files=page_budget_output_files,
                started_at=page_budget_started_at,
                finished_at=utc_now_iso(),
            )
            output_files_by_subflow["page_budget_adjustment_loop"] = (
                page_budget_output_files
            )
            final_success = False
            final_published = False

            try:
                loaded_manifest = json.loads(
                    paths["manifest_path"].read_text(encoding="utf-8")
                )
            except Exception:
                loaded_manifest = {}
            page_budget_manifest_payload = (
                dict(loaded_manifest)
                if isinstance(loaded_manifest, dict)
                else _manifest_payload(paths=paths, request_payload=request_payload)
            )
            page_budget_manifest_payload["success"] = False
            page_budget_manifest_payload["reason"] = final_reason
            page_budget_manifest_payload["published"] = False
            page_budget_manifest_payload["implemented"] = False
            page_budget_manifest_payload["status"] = "partial_development"
            page_budget_manifest_payload["paper_path"] = str(paths["paper_path"])
            page_budget_manifest_payload["pdf_path"] = str(paths["pdf_path"])
            page_budget_manifest_payload["paper_source_mode"] = "v2_compiled"
            page_budget_manifest_payload["implemented_subflows"] = (
                _business_subflow_ids_through("page_budget_adjustment_loop")
            )
            page_budget_manifest_payload.setdefault(
                "compile_outputs",
                {
                    "compile_bundle_path": str(paths["compile_bundle_path"]),
                    "compile_record_path": str(paths["compile_record_path"]),
                    "pdf_path": str(paths["pdf_path"]),
                    "paper_tex_path": str(paths["paper_tex_path"])
                    if paths["paper_tex_path"].exists()
                    else "",
                },
            )
            page_budget_manifest_payload["page_budget_outputs"] = {
                "page_budget_bundle_path": str(paths["page_budget_bundle_path"]),
                "page_budget_record_path": str(paths["page_budget_record_path"]),
                "page_budget_status": current_page_budget_status,
                "blocked_reason": current_page_budget_blocked_reason,
                "actual_main_page_count": int(
                    page_budget_payloads.get("actual_main_page_count", 0) or 0
                ),
                "main_text_page_target": int(
                    page_budget_payloads.get("main_text_page_target", 0) or 0
                ),
                "round_count": int(page_budget_payloads.get("round_count", 0) or 0),
            }
            for stale_downstream_key in (
                "light_content_review_outputs",
                "render_outputs",
                "pdf_review_outputs",
                "review_blocked_patch_outputs",
                "route_audit_outputs",
                "publish_outputs",
            ):
                page_budget_manifest_payload.pop(stale_downstream_key, None)
            page_budget_manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at page_budget_adjustment_loop; light content review, render, PDF review, and publish gates remain explicit later subflows.",
            ]
            _write_json(paths["manifest_path"], page_budget_manifest_payload)
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="page_budget_adjustment_loop",
                output_files_by_subflow=output_files_by_subflow,
            )
        except Exception as exc:
            error_text = str(exc).strip()
            try:
                cleanup_page_budget_outputs(paths=paths)
            except Exception as cleanup_exc:
                error_text = (
                    error_text
                    + " | page_budget_terminal_artifact_cleanup_failed: "
                    + str(cleanup_exc).strip()
                )
            current_page_budget_status = ""
            current_page_budget_blocked_reason = ""
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="page_budget_adjustment_loop",
                status="failed",
                inputs_ready=_page_budget_failure_inputs_ready(error_text),
                outputs_present=False,
                implemented=True,
                notes=[
                    "page_budget_adjustment_loop resume failed before completion: "
                    + error_text,
                ],
                output_files=[],
                started_at=page_budget_started_at,
                finished_at=utc_now_iso(),
            )
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False

        current_light_content_review_status = ""
        current_light_content_review_blocked_reason = ""
        current_review_blocked_patch_record_path = ""
        current_review_blocked_patch_contract_path = ""
        current_route_audit_path = ""
        current_route_audit_status = ""
        current_publish_bundle_path = ""
        current_publish_gate_path = ""
        current_gate_decision = ""
        current_publish_blocked_reason = ""
        current_publish_blocking_issue_count = 0
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "light_content_review":
        light_content_review_started_at = utc_now_iso()
        try:
            materialize_light_content_review_bundle(paths=paths)
            light_content_review_payloads = run_light_content_review(paths=paths)
            if not light_content_review_payloads.get(
                "completion_contract_satisfied", False
            ):
                raise RuntimeError("light_content_review completion contract unsatisfied")
            current_light_content_review_status = str(
                light_content_review_payloads.get(
                    "light_content_review_status", ""
                )
                or ""
            )
            current_light_content_review_blocked_reason = str(
                light_content_review_payloads.get("blocked_reason", "") or ""
            )
            light_content_review_output_files = [
                str(path)
                for path in light_content_review_payloads.get("output_files", [])
                if str(path or "").strip()
            ]
            light_content_review_notes = [
                "Resume reran light content review from canonical page-budget outputs.",
                "Resume stopped before render_capture and did not enter PDF review, patch, audit, or publish gates.",
            ]
            if current_light_content_review_status == "completed":
                light_content_review_notes.append(
                    "The light content review gate is satisfied for the active compiled artifacts."
                )
                final_reason = "paper_stage_v2_resumed_through_light_content_review"
            else:
                light_content_review_notes.append(
                    "The light content review gate remains blocked; downstream render and review gates remain closed."
                )
                final_reason = (
                    current_light_content_review_blocked_reason
                    or "light_content_review_blocked"
                )
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="light_content_review",
                status=current_light_content_review_status or "blocked",
                inputs_ready=True,
                outputs_present=True,
                implemented=True,
                notes=light_content_review_notes,
                output_files=light_content_review_output_files,
                started_at=light_content_review_started_at,
                finished_at=utc_now_iso(),
            )
            output_files_by_subflow["light_content_review"] = (
                light_content_review_output_files
            )
            final_success = False
            final_published = False

            try:
                loaded_manifest = json.loads(
                    paths["manifest_path"].read_text(encoding="utf-8")
                )
            except Exception:
                loaded_manifest = {}
            light_content_review_manifest_payload = (
                dict(loaded_manifest)
                if isinstance(loaded_manifest, dict)
                else _manifest_payload(paths=paths, request_payload=request_payload)
            )
            light_content_review_manifest_payload["success"] = False
            light_content_review_manifest_payload["reason"] = final_reason
            light_content_review_manifest_payload["published"] = False
            light_content_review_manifest_payload["implemented"] = False
            light_content_review_manifest_payload["status"] = "partial_development"
            light_content_review_manifest_payload["paper_path"] = str(paths["paper_path"])
            light_content_review_manifest_payload["pdf_path"] = str(paths["pdf_path"])
            light_content_review_manifest_payload[
                "paper_source_mode"
            ] = "v2_compiled"
            light_content_review_manifest_payload["implemented_subflows"] = (
                _business_subflow_ids_through("light_content_review")
            )
            light_content_review_manifest_payload.setdefault(
                "compile_outputs",
                {
                    "compile_bundle_path": str(paths["compile_bundle_path"]),
                    "compile_record_path": str(paths["compile_record_path"]),
                    "pdf_path": str(paths["pdf_path"]),
                    "paper_tex_path": str(paths["paper_tex_path"])
                    if paths["paper_tex_path"].exists()
                    else "",
                },
            )
            light_content_review_manifest_payload.setdefault(
                "page_budget_outputs",
                {
                    "page_budget_bundle_path": str(paths["page_budget_bundle_path"]),
                    "page_budget_record_path": str(paths["page_budget_record_path"]),
                    "page_budget_status": current_page_budget_status,
                    "blocked_reason": current_page_budget_blocked_reason,
                },
            )
            light_content_review_manifest_payload[
                "light_content_review_outputs"
            ] = {
                "light_content_review_bundle_path": str(
                    paths["light_content_review_bundle_path"]
                ),
                "light_content_review_verdict_path": str(
                    paths["light_content_review_verdict_path"]
                ),
                "light_content_review_issue_packet_path": str(
                    paths["light_content_review_issue_packet_path"]
                ),
                "review_verdict": str(
                    light_content_review_payloads.get("review_verdict", "") or ""
                ),
                "light_content_review_status": current_light_content_review_status,
                "blocked_reason": current_light_content_review_blocked_reason,
                "issue_count": int(
                    light_content_review_payloads.get("issue_count", 0) or 0
                ),
                "blocking_issue_count": int(
                    light_content_review_payloads.get("blocking_issue_count", 0)
                    or 0
                ),
            }
            for stale_downstream_key in (
                "render_outputs",
                "pdf_review_outputs",
                "review_blocked_patch_outputs",
                "route_audit_outputs",
                "publish_outputs",
            ):
                light_content_review_manifest_payload.pop(stale_downstream_key, None)
            light_content_review_manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at light_content_review; render, PDF review, patch, audit, and publish gates remain explicit later subflows.",
            ]
            _write_json(paths["manifest_path"], light_content_review_manifest_payload)
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="light_content_review",
                output_files_by_subflow=output_files_by_subflow,
            )
        except Exception as exc:
            error_text = str(exc).strip()
            try:
                cleanup_light_content_review_outputs(paths=paths)
            except Exception as cleanup_exc:
                error_text = (
                    error_text
                    + " | light_content_review_terminal_artifact_cleanup_failed: "
                    + str(cleanup_exc).strip()
                )
            current_light_content_review_status = ""
            current_light_content_review_blocked_reason = ""
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="light_content_review",
                status="failed",
                inputs_ready=_light_content_review_failure_inputs_ready(error_text),
                outputs_present=False,
                implemented=True,
                notes=[
                    "light_content_review resume failed before completion: "
                    + error_text,
                ],
                output_files=[],
                started_at=light_content_review_started_at,
                finished_at=utc_now_iso(),
            )
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False

        current_review_blocked_patch_record_path = ""
        current_review_blocked_patch_contract_path = ""
        current_route_audit_path = ""
        current_route_audit_status = ""
        current_publish_bundle_path = ""
        current_publish_gate_path = ""
        current_gate_decision = ""
        current_publish_blocked_reason = ""
        current_publish_blocking_issue_count = 0
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "render_capture":
        render_capture_started_at = utc_now_iso()
        try:
            materialize_render_capture_bundle(paths=paths)
            render_capture_payloads = run_render_capture(paths=paths)
            if not render_capture_payloads.get(
                "completion_contract_satisfied", False
            ):
                raise RuntimeError("render_capture completion contract unsatisfied")
            current_render_capture_status = str(
                render_capture_payloads.get("render_status", "") or "completed"
            ).strip()
            if current_render_capture_status != "completed":
                raise RuntimeError(
                    "render_capture status not completed:"
                    + (current_render_capture_status or "missing")
                )
            render_capture_output_files = [
                str(path)
                for path in render_capture_payloads.get("output_files", [])
                if str(path or "").strip()
            ]
            render_capture_notes = [
                "Resume reran render_capture from page-budget outputs, the light-content-review pass verdict, and paper.pdf.",
                "Resume stopped before pdf_review, review patch, audit, and publish gates.",
            ]
            if str(render_capture_payloads.get("capture_quality", "") or "") == "degraded":
                render_capture_notes.append(
                    "Render capture completed in degraded mode; inspect render_manifest.json warnings for renderer limitations or missing page images."
                )
            else:
                render_capture_notes.append(
                    "Render capture completed with page index artifacts aligned to the canonical paper.pdf."
                )
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="render_capture",
                status=current_render_capture_status,
                inputs_ready=True,
                outputs_present=True,
                implemented=True,
                notes=render_capture_notes,
                output_files=render_capture_output_files,
                started_at=render_capture_started_at,
                finished_at=utc_now_iso(),
            )
            output_files_by_subflow["render_capture"] = render_capture_output_files
            final_reason = "paper_stage_v2_resumed_through_render_capture"
            final_success = False
            final_published = False

            try:
                loaded_manifest = json.loads(
                    paths["manifest_path"].read_text(encoding="utf-8")
                )
            except Exception:
                loaded_manifest = {}
            render_manifest_payload = (
                dict(loaded_manifest)
                if isinstance(loaded_manifest, dict)
                else _manifest_payload(paths=paths, request_payload=request_payload)
            )
            render_manifest_payload["success"] = False
            render_manifest_payload["reason"] = final_reason
            render_manifest_payload["published"] = False
            render_manifest_payload["implemented"] = False
            render_manifest_payload["status"] = "partial_development"
            render_manifest_payload["paper_path"] = str(paths["paper_path"])
            render_manifest_payload["pdf_path"] = str(paths["pdf_path"])
            render_manifest_payload["paper_source_mode"] = "v2_compiled"
            render_manifest_payload["implemented_subflows"] = (
                _business_subflow_ids_through("render_capture")
            )
            render_manifest_payload.setdefault(
                "compile_outputs",
                {
                    "compile_bundle_path": str(paths["compile_bundle_path"]),
                    "compile_record_path": str(paths["compile_record_path"]),
                    "pdf_path": str(paths["pdf_path"]),
                    "paper_tex_path": str(paths["paper_tex_path"])
                    if paths["paper_tex_path"].exists()
                    else "",
                },
            )
            render_manifest_payload.setdefault(
                "page_budget_outputs",
                {
                    "page_budget_bundle_path": str(paths["page_budget_bundle_path"]),
                    "page_budget_record_path": str(paths["page_budget_record_path"]),
                    "page_budget_status": current_page_budget_status,
                    "blocked_reason": current_page_budget_blocked_reason,
                },
            )
            render_manifest_payload.setdefault(
                "light_content_review_outputs",
                {
                    "light_content_review_bundle_path": str(
                        paths["light_content_review_bundle_path"]
                    ),
                    "light_content_review_verdict_path": str(
                        paths["light_content_review_verdict_path"]
                    ),
                    "light_content_review_issue_packet_path": str(
                        paths["light_content_review_issue_packet_path"]
                    ),
                    "light_content_review_status": current_light_content_review_status,
                    "blocked_reason": current_light_content_review_blocked_reason,
                },
            )
            render_manifest_payload["render_outputs"] = {
                "render_capture_bundle_path": str(paths["render_capture_bundle_path"]),
                "render_manifest_path": str(paths["render_manifest_path"]),
                "page_index_path": str(paths["page_index_path"]),
                "page_images_dir": str(paths["render_page_images_dir"]),
                "render_capture_status": current_render_capture_status,
                "capture_quality": str(
                    render_capture_payloads.get("capture_quality", "") or ""
                ),
                "warnings": list(render_capture_payloads.get("warnings", [])),
            }
            for stale_downstream_key in (
                "pdf_review_outputs",
                "review_blocked_patch_outputs",
                "route_audit_outputs",
                "publish_outputs",
            ):
                render_manifest_payload.pop(stale_downstream_key, None)
            render_manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at render_capture; PDF review, patch, audit, and publish gates remain explicit later subflows.",
            ]
            _write_json(paths["manifest_path"], render_manifest_payload)
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="render_capture",
                output_files_by_subflow=output_files_by_subflow,
            )
        except Exception as exc:
            error_text = str(exc).strip()
            try:
                cleanup_render_capture_outputs(paths=paths)
            except Exception as cleanup_exc:
                error_text = (
                    error_text
                    + " | render_capture_terminal_artifact_cleanup_failed: "
                    + str(cleanup_exc).strip()
                )
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="render_capture",
                status="failed",
                inputs_ready=_render_capture_failure_inputs_ready(error_text),
                outputs_present=False,
                implemented=True,
                notes=[
                    "render_capture resume failed before completion: "
                    + error_text,
                ],
                output_files=[],
                started_at=render_capture_started_at,
                finished_at=utc_now_iso(),
            )
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False

        current_review_blocked_patch_record_path = ""
        current_review_blocked_patch_contract_path = ""
        current_route_audit_path = ""
        current_route_audit_status = ""
        current_publish_bundle_path = ""
        current_publish_gate_path = ""
        current_gate_decision = ""
        current_publish_blocked_reason = ""
        current_publish_blocking_issue_count = 0
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "pdf_review":
        pdf_review_started_at = utc_now_iso()
        try:
            materialize_pdf_review_bundle(paths=paths)
            pdf_review_payloads = run_pdf_review(paths=paths)
            if not pdf_review_payloads.get(
                "completion_contract_satisfied", False
            ):
                raise RuntimeError("pdf_review completion contract unsatisfied")
            pdf_review_output_files = [
                str(path)
                for path in pdf_review_payloads.get("output_files", [])
                if str(path or "").strip()
            ]
            current_pdf_review_verdict = str(
                pdf_review_payloads.get("review_verdict", "") or ""
            ).strip().lower()
            pdf_review_notes = [
                "Resume reran pdf_review from render_capture outputs and compile_record.json.",
                "Resume stopped before review_blocked_patch_loop, route_audit, and publish gates.",
            ]
            if current_pdf_review_verdict == "pass":
                pdf_review_notes.append(
                    "PDF review completed without blocking issues on the canonical render-owned artifacts."
                )
            else:
                pdf_review_notes.append(
                    "PDF review completed with blocking issues; downstream patch handling remains an explicit later subflow."
                )
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="pdf_review",
                status="completed",
                inputs_ready=True,
                outputs_present=True,
                implemented=True,
                notes=pdf_review_notes,
                output_files=pdf_review_output_files,
                started_at=pdf_review_started_at,
                finished_at=utc_now_iso(),
            )
            output_files_by_subflow["pdf_review"] = pdf_review_output_files
            final_reason = "paper_stage_v2_resumed_through_pdf_review"
            final_success = False
            final_published = False

            try:
                loaded_manifest = json.loads(
                    paths["manifest_path"].read_text(encoding="utf-8")
                )
            except Exception:
                loaded_manifest = {}
            pdf_review_manifest_payload = (
                dict(loaded_manifest)
                if isinstance(loaded_manifest, dict)
                else _manifest_payload(paths=paths, request_payload=request_payload)
            )
            pdf_review_manifest_payload["success"] = False
            pdf_review_manifest_payload["reason"] = final_reason
            pdf_review_manifest_payload["published"] = False
            pdf_review_manifest_payload["implemented"] = False
            pdf_review_manifest_payload["status"] = "partial_development"
            pdf_review_manifest_payload["paper_path"] = str(paths["paper_path"])
            pdf_review_manifest_payload["pdf_path"] = str(paths["pdf_path"])
            pdf_review_manifest_payload["paper_source_mode"] = "v2_compiled"
            pdf_review_manifest_payload["implemented_subflows"] = (
                _business_subflow_ids_through("pdf_review")
            )
            pdf_review_manifest_payload.setdefault(
                "compile_outputs",
                {
                    "compile_bundle_path": str(paths["compile_bundle_path"]),
                    "compile_record_path": str(paths["compile_record_path"]),
                    "pdf_path": str(paths["pdf_path"]),
                    "paper_tex_path": str(paths["paper_tex_path"])
                    if paths["paper_tex_path"].exists()
                    else "",
                },
            )
            pdf_review_manifest_payload.setdefault(
                "page_budget_outputs",
                {
                    "page_budget_bundle_path": str(paths["page_budget_bundle_path"]),
                    "page_budget_record_path": str(paths["page_budget_record_path"]),
                    "page_budget_status": current_page_budget_status,
                    "blocked_reason": current_page_budget_blocked_reason,
                },
            )
            pdf_review_manifest_payload.setdefault(
                "light_content_review_outputs",
                {
                    "light_content_review_bundle_path": str(
                        paths["light_content_review_bundle_path"]
                    ),
                    "light_content_review_verdict_path": str(
                        paths["light_content_review_verdict_path"]
                    ),
                    "light_content_review_issue_packet_path": str(
                        paths["light_content_review_issue_packet_path"]
                    ),
                    "light_content_review_status": current_light_content_review_status,
                    "blocked_reason": current_light_content_review_blocked_reason,
                },
            )
            pdf_review_manifest_payload.setdefault(
                "render_outputs",
                {
                    "render_capture_bundle_path": str(
                        paths["render_capture_bundle_path"]
                    ),
                    "render_manifest_path": str(paths["render_manifest_path"]),
                    "page_index_path": str(paths["page_index_path"]),
                    "page_images_dir": str(paths["render_page_images_dir"]),
                    "render_capture_status": "completed",
                },
            )
            pdf_review_manifest_payload["pdf_review_outputs"] = {
                "pdf_review_bundle_path": str(paths["pdf_review_bundle_path"]),
                "pdf_review_verdict_path": str(paths["pdf_review_verdict_path"]),
                "pdf_review_issue_packet_path": str(
                    paths["pdf_review_issue_packet_path"]
                ),
                "pdf_review_status": "completed",
                "review_verdict": current_pdf_review_verdict,
                "issue_count": int(pdf_review_payloads.get("issue_count", 0) or 0),
                "blocking_issue_count": int(
                    pdf_review_payloads.get("blocking_issue_count", 0) or 0
                ),
            }
            for stale_downstream_key in (
                "review_blocked_patch_outputs",
                "route_audit_outputs",
                "publish_outputs",
            ):
                pdf_review_manifest_payload.pop(stale_downstream_key, None)
            pdf_review_manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at pdf_review; patch, audit, and publish gates remain explicit later subflows.",
            ]
            _write_json(paths["manifest_path"], pdf_review_manifest_payload)
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="pdf_review",
                output_files_by_subflow=output_files_by_subflow,
            )
        except Exception as exc:
            error_text = str(exc).strip()
            try:
                cleanup_pdf_review_outputs(paths=paths)
            except Exception as cleanup_exc:
                error_text = (
                    error_text
                    + " | pdf_review_terminal_artifact_cleanup_failed: "
                    + str(cleanup_exc).strip()
                )
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="pdf_review",
                status="failed",
                inputs_ready=_pdf_review_failure_inputs_ready(error_text),
                outputs_present=False,
                implemented=True,
                notes=[
                    "pdf_review resume failed before completion: "
                    + error_text,
                ],
                output_files=[],
                started_at=pdf_review_started_at,
                finished_at=utc_now_iso(),
            )
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False

        current_review_blocked_patch_record_path = ""
        current_review_blocked_patch_contract_path = ""
        current_route_audit_path = ""
        current_route_audit_status = ""
        current_publish_bundle_path = ""
        current_publish_gate_path = ""
        current_gate_decision = ""
        current_publish_blocked_reason = ""
        current_publish_blocking_issue_count = 0
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "review_blocked_patch_loop":
        review_blocked_patch_started_at = utc_now_iso()
        review_blocked_patch_committed = False
        try:
            review_blocked_patch_payloads = materialize_and_run_review_blocked_patch_loop(
                paths=paths
            )
            review_blocked_patch_committed = True
            review_blocked_patch_notes = [
                "Resume reran review_blocked_patch_loop from PDF review outputs.",
                "Resume stopped before route_audit and publish gates.",
            ]
            if review_blocked_patch_payloads.get("patch_required", False):
                review_blocked_patch_notes.append(
                    "Blocking PDF review issues were packaged into a read-only V2 patch contract for later revision."
                )
            else:
                review_blocked_patch_notes.append(
                    "No blocking PDF review issues remained, so only the lineage-safe patch record was written."
                )
            (
                subflow_states,
                output_files_by_subflow,
                current_review_blocked_patch_record_path,
                current_review_blocked_patch_contract_path,
            ) = _apply_committed_review_blocked_patch_payload(
                subflow_states=subflow_states,
                materialized_output_files_by_subflow=output_files_by_subflow,
                payload=review_blocked_patch_payloads,
                started_at=review_blocked_patch_started_at,
                notes=review_blocked_patch_notes,
            )
            final_reason = "paper_stage_v2_resumed_through_review_blocked_patch_loop"
            final_success = False
            final_published = False

            try:
                loaded_manifest = json.loads(
                    paths["manifest_path"].read_text(encoding="utf-8")
                )
            except Exception:
                loaded_manifest = {}
            review_blocked_manifest_payload = (
                dict(loaded_manifest)
                if isinstance(loaded_manifest, dict)
                else _manifest_payload(paths=paths, request_payload=request_payload)
            )
            review_blocked_manifest_payload["success"] = False
            review_blocked_manifest_payload["reason"] = final_reason
            review_blocked_manifest_payload["published"] = False
            review_blocked_manifest_payload["implemented"] = False
            review_blocked_manifest_payload["status"] = "partial_development"
            review_blocked_manifest_payload["paper_path"] = str(paths["paper_path"])
            review_blocked_manifest_payload["pdf_path"] = str(paths["pdf_path"])
            review_blocked_manifest_payload["paper_source_mode"] = "v2_compiled"
            review_blocked_manifest_payload["implemented_subflows"] = (
                _business_subflow_ids_through("review_blocked_patch_loop")
            )
            review_blocked_manifest_payload.setdefault(
                "compile_outputs",
                {
                    "compile_bundle_path": str(paths["compile_bundle_path"]),
                    "compile_record_path": str(paths["compile_record_path"]),
                    "pdf_path": str(paths["pdf_path"]),
                    "paper_tex_path": str(paths["paper_tex_path"])
                    if paths["paper_tex_path"].exists()
                    else "",
                },
            )
            review_blocked_manifest_payload.setdefault(
                "page_budget_outputs",
                {
                    "page_budget_bundle_path": str(paths["page_budget_bundle_path"]),
                    "page_budget_record_path": str(paths["page_budget_record_path"]),
                    "page_budget_status": current_page_budget_status,
                    "blocked_reason": current_page_budget_blocked_reason,
                },
            )
            review_blocked_manifest_payload.setdefault(
                "light_content_review_outputs",
                {
                    "light_content_review_bundle_path": str(
                        paths["light_content_review_bundle_path"]
                    ),
                    "light_content_review_verdict_path": str(
                        paths["light_content_review_verdict_path"]
                    ),
                    "light_content_review_issue_packet_path": str(
                        paths["light_content_review_issue_packet_path"]
                    ),
                    "light_content_review_status": current_light_content_review_status,
                    "blocked_reason": current_light_content_review_blocked_reason,
                },
            )
            review_blocked_manifest_payload.setdefault(
                "render_outputs",
                {
                    "render_capture_bundle_path": str(
                        paths["render_capture_bundle_path"]
                    ),
                    "render_manifest_path": str(paths["render_manifest_path"]),
                    "page_index_path": str(paths["page_index_path"]),
                    "page_images_dir": str(paths["render_page_images_dir"]),
                    "render_capture_status": "completed",
                },
            )
            review_blocked_manifest_payload.setdefault(
                "pdf_review_outputs",
                {
                    "pdf_review_bundle_path": str(paths["pdf_review_bundle_path"]),
                    "pdf_review_verdict_path": str(paths["pdf_review_verdict_path"]),
                    "pdf_review_issue_packet_path": str(
                        paths["pdf_review_issue_packet_path"]
                    ),
                    "pdf_review_status": "completed",
                },
            )
            review_blocked_manifest_payload["review_blocked_patch_outputs"] = {
                "review_blocked_patch_bundle_path": str(
                    paths["review_blocked_patch_bundle_path"]
                ),
                "review_blocked_patch_record_path": (
                    current_review_blocked_patch_record_path
                ),
                "review_blocked_patch_contract_path": (
                    current_review_blocked_patch_contract_path
                ),
                "review_verdict": str(
                    review_blocked_patch_payloads.get("review_verdict", "") or ""
                ),
                "patch_required": bool(
                    review_blocked_patch_payloads.get("patch_required", False)
                ),
                "patch_loop_status": str(
                    review_blocked_patch_payloads.get("patch_loop_status", "") or ""
                ),
                "issue_count": int(
                    review_blocked_patch_payloads.get("issue_count", 0) or 0
                ),
                "blocking_issue_count": int(
                    review_blocked_patch_payloads.get("blocking_issue_count", 0) or 0
                ),
                "rounds_attempted": int(
                    review_blocked_patch_payloads.get("rounds_attempted", 0) or 0
                ),
                "max_rounds": int(
                    review_blocked_patch_payloads.get("max_rounds", 0) or 0
                ),
                "planned_patch_ids": list(
                    review_blocked_patch_payloads.get("planned_patch_ids", []) or []
                ),
                "remaining_issue_ids": list(
                    review_blocked_patch_payloads.get("remaining_issue_ids", []) or []
                ),
            }
            for stale_downstream_key in ("route_audit_outputs", "publish_outputs"):
                review_blocked_manifest_payload.pop(stale_downstream_key, None)
            review_blocked_manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at review_blocked_patch_loop; route audit and publish gates remain explicit later subflows.",
            ]
            _write_json(paths["manifest_path"], review_blocked_manifest_payload)
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="review_blocked_patch_loop",
                output_files_by_subflow=output_files_by_subflow,
            )
        except Exception as exc:
            error_text = str(exc).strip()
            if review_blocked_patch_committed:
                (
                    subflow_states,
                    output_files_by_subflow,
                    current_review_blocked_patch_record_path,
                    current_review_blocked_patch_contract_path,
                ) = _apply_committed_review_blocked_patch_payload(
                    subflow_states=subflow_states,
                    materialized_output_files_by_subflow=output_files_by_subflow,
                    payload=review_blocked_patch_payloads,
                    started_at=review_blocked_patch_started_at,
                    notes=[
                        *review_blocked_patch_notes,
                        "Step 19 committed before resume finalization failed: "
                        + error_text,
                    ],
                )
                committed_io_contract = _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through("review_blocked_patch_loop")
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="review_blocked_patch_loop",
                        output_files_by_subflow=output_files_by_subflow,
                    ),
                )
                try:
                    _write_json(paths["io_contract_path"], committed_io_contract)
                except Exception as persist_exc:
                    error_text = (
                        error_text
                        + " | review_blocked_patch_failed_io_contract_persist_failed: "
                        + str(persist_exc).strip()
                    )
            else:
                current_review_blocked_patch_record_path = ""
                current_review_blocked_patch_contract_path = ""
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="review_blocked_patch_loop",
                    status="failed",
                    inputs_ready=_review_blocked_patch_failure_inputs_ready(error_text),
                    outputs_present=False,
                    implemented=True,
                    notes=[
                        "review_blocked_patch_loop resume failed before completion: "
                        + error_text,
                    ],
                    output_files=[],
                    started_at=review_blocked_patch_started_at,
                    finished_at=utc_now_iso(),
                )
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False

        current_route_audit_path = ""
        current_route_audit_status = ""
        current_publish_bundle_path = ""
        current_publish_gate_path = ""
        current_gate_decision = ""
        current_publish_blocked_reason = ""
        current_publish_blocking_issue_count = 0
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    if resume_from_subflow == "route_audit":
        route_audit_started_at = utc_now_iso()
        try:
            materialize_route_audit_bundle(paths=paths)
            route_audit_payloads = run_route_audit(paths=paths)
            if not route_audit_payloads.get("completion_contract_satisfied", False):
                raise RuntimeError("route_audit completion contract unsatisfied")
            current_route_audit_path = str(
                route_audit_payloads.get("route_audit_path", "") or ""
            )
            current_publish_bundle_path = str(
                route_audit_payloads.get("publish_bundle_path", "") or ""
            )
            current_route_audit_status = str(
                route_audit_payloads.get("route_audit_status", "") or "completed"
            )
            if not current_route_audit_path or not current_publish_bundle_path:
                raise RuntimeError("route_audit missing terminal output path")
            route_audit_output_files = [
                str(path)
                for path in route_audit_payloads.get("output_files", [])
                if str(path or "").strip()
            ]
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="route_audit",
                status="completed",
                inputs_ready=True,
                outputs_present=True,
                implemented=True,
                notes=[
                    "Resume reran route_audit from the frozen review-blocked patch lineage.",
                    "Resume stopped before gate_results_publish_status.",
                ],
                output_files=route_audit_output_files,
                started_at=route_audit_started_at,
                finished_at=utc_now_iso(),
            )
            output_files_by_subflow["route_audit"] = route_audit_output_files
            final_reason = "paper_stage_v2_resumed_through_route_audit"
            final_success = False
            final_published = False

            try:
                loaded_manifest = json.loads(
                    paths["manifest_path"].read_text(encoding="utf-8")
                )
            except Exception:
                loaded_manifest = {}
            route_audit_manifest_payload = (
                dict(loaded_manifest)
                if isinstance(loaded_manifest, dict)
                else _manifest_payload(paths=paths, request_payload=request_payload)
            )
            route_audit_manifest_payload["success"] = False
            route_audit_manifest_payload["reason"] = final_reason
            route_audit_manifest_payload["published"] = False
            route_audit_manifest_payload["implemented"] = False
            route_audit_manifest_payload["status"] = "partial_development"
            route_audit_manifest_payload["paper_path"] = str(paths["paper_path"])
            route_audit_manifest_payload["pdf_path"] = str(paths["pdf_path"])
            route_audit_manifest_payload["paper_source_mode"] = "v2_compiled"
            route_audit_manifest_payload["implemented_subflows"] = (
                _business_subflow_ids_through("route_audit")
            )
            route_audit_manifest_payload.setdefault(
                "compile_outputs",
                {
                    "compile_bundle_path": str(paths["compile_bundle_path"]),
                    "compile_record_path": str(paths["compile_record_path"]),
                    "pdf_path": str(paths["pdf_path"]),
                    "paper_tex_path": str(paths["paper_tex_path"])
                    if paths["paper_tex_path"].exists()
                    else "",
                },
            )
            route_audit_manifest_payload.setdefault(
                "page_budget_outputs",
                {
                    "page_budget_bundle_path": str(paths["page_budget_bundle_path"]),
                    "page_budget_record_path": str(paths["page_budget_record_path"]),
                    "page_budget_status": current_page_budget_status,
                    "blocked_reason": current_page_budget_blocked_reason,
                },
            )
            route_audit_manifest_payload.setdefault(
                "light_content_review_outputs",
                {
                    "light_content_review_bundle_path": str(
                        paths["light_content_review_bundle_path"]
                    ),
                    "light_content_review_verdict_path": str(
                        paths["light_content_review_verdict_path"]
                    ),
                    "light_content_review_issue_packet_path": str(
                        paths["light_content_review_issue_packet_path"]
                    ),
                    "light_content_review_status": current_light_content_review_status,
                    "blocked_reason": current_light_content_review_blocked_reason,
                },
            )
            route_audit_manifest_payload.setdefault(
                "render_outputs",
                {
                    "render_capture_bundle_path": str(
                        paths["render_capture_bundle_path"]
                    ),
                    "render_manifest_path": str(paths["render_manifest_path"]),
                    "page_index_path": str(paths["page_index_path"]),
                    "page_images_dir": str(paths["render_page_images_dir"]),
                    "render_capture_status": "completed",
                },
            )
            route_audit_manifest_payload.setdefault(
                "pdf_review_outputs",
                {
                    "pdf_review_bundle_path": str(paths["pdf_review_bundle_path"]),
                    "pdf_review_verdict_path": str(paths["pdf_review_verdict_path"]),
                    "pdf_review_issue_packet_path": str(
                        paths["pdf_review_issue_packet_path"]
                    ),
                    "pdf_review_status": "completed",
                },
            )
            route_audit_manifest_payload.setdefault(
                "review_blocked_patch_outputs",
                {
                    "review_blocked_patch_bundle_path": str(
                        paths["review_blocked_patch_bundle_path"]
                    ),
                    "review_blocked_patch_record_path": (
                        current_review_blocked_patch_record_path
                    ),
                    "review_blocked_patch_contract_path": (
                        current_review_blocked_patch_contract_path
                    ),
                },
            )
            route_audit_manifest_payload["route_audit_outputs"] = {
                "route_audit_bundle_path": str(paths["route_audit_bundle_path"]),
                "route_audit_path": current_route_audit_path,
                "route_audit_status": current_route_audit_status,
                "publish_bundle_path": current_publish_bundle_path,
                "review_verdict": str(
                    route_audit_payloads.get("review_verdict", "") or ""
                ),
                "patch_required": bool(
                    route_audit_payloads.get("patch_required", False)
                ),
                "issue_count": int(route_audit_payloads.get("issue_count", 0) or 0),
                "blocking_issue_count": int(
                    route_audit_payloads.get("blocking_issue_count", 0) or 0
                ),
            }
            route_audit_manifest_payload.pop("publish_outputs", None)
            route_audit_manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Resume stopped at route_audit; publish gate remains an explicit later subflow.",
            ]
            _write_json(paths["manifest_path"], route_audit_manifest_payload)
            _persist_resume_progress(
                paths=paths,
                subflow_states=subflow_states,
                last_subflow_id="route_audit",
                output_files_by_subflow=output_files_by_subflow,
            )
        except Exception as exc:
            error_text = str(exc).strip()
            error_text += _cleanup_route_audit_after_failure(paths=paths)
            current_route_audit_path = ""
            current_route_audit_status = ""
            current_publish_bundle_path = ""
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="route_audit",
                status="failed",
                inputs_ready=_route_audit_failure_inputs_ready(error_text),
                outputs_present=False,
                implemented=True,
                notes=[
                    "route_audit resume failed before completion: " + error_text,
                ],
                output_files=[],
                started_at=route_audit_started_at,
                finished_at=utc_now_iso(),
            )
            final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {error_text}"
            final_success = False
            final_published = False

        current_publish_gate_path = ""
        current_gate_decision = ""
        current_publish_blocked_reason = ""
        current_publish_blocking_issue_count = 0
        status_payload, _ = _persist_resume_terminal(
            paths=paths,
            request_payload=request_payload,
            subflow_states=subflow_states,
            final_success=final_success,
            final_published=final_published,
            final_reason=final_reason,
            current_content_review_patch_contract_path=current_content_review_patch_contract_path,
            current_promote_status=current_promote_status,
            current_promote_blocked_reason=current_promote_blocked_reason,
            current_page_budget_status=current_page_budget_status,
            current_page_budget_blocked_reason=current_page_budget_blocked_reason,
            current_light_content_review_status=current_light_content_review_status,
            current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
            current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
            current_route_audit_path=current_route_audit_path,
            current_route_audit_status=current_route_audit_status,
            current_publish_bundle_path=current_publish_bundle_path,
            current_publish_gate_path=current_publish_gate_path,
            current_gate_decision=current_gate_decision,
            current_publish_blocked_reason=current_publish_blocked_reason,
            current_publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        return _result_payload(
            paths=paths,
            status_payload=status_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=current_content_review_patch_contract_path,
            review_blocked_patch_record_path=current_review_blocked_patch_record_path,
            review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        )

    resume_index = DOWNSTREAM_RESUME_SUBFLOW_IDS.index(resume_from_subflow)

    def should_run(subflow_id: str) -> bool:
        return DOWNSTREAM_RESUME_SUBFLOW_IDS.index(subflow_id) >= resume_index

    try:
        if should_run("writeup_compile"):
            started_at = utc_now_iso()
            try:
                materialize_compile_bundle(paths=paths)
                payload = run_writeup_compile(paths=paths)
                if not payload.get("completion_contract_satisfied", False):
                    raise RuntimeError("writeup_compile completion contract unsatisfied")
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="writeup_compile",
                    status="completed",
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=[
                        "Resume reran compile from promoted canonical paper.md and refreshed canonical compile outputs.",
                    ],
                    output_files=payload["output_files"],
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                output_files_by_subflow["writeup_compile"] = payload["output_files"]
                _persist_resume_progress(
                    paths=paths,
                    subflow_states=subflow_states,
                    last_subflow_id="writeup_compile",
                    output_files_by_subflow=output_files_by_subflow,
                )
            except Exception as exc:
                error_text = str(exc).strip() + _cleanup_compile_after_failure(paths=paths)
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="writeup_compile",
                    status="failed",
                    inputs_ready=_compile_failure_inputs_ready(error_text),
                    outputs_present=False,
                    implemented=True,
                    notes=["writeup_compile resume failed before completion: " + error_text],
                    output_files=[],
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                raise RuntimeError(error_text) from exc

        if should_run("page_budget_adjustment_loop"):
            started_at = utc_now_iso()
            try:
                materialize_page_budget_bundle(paths=paths)
                payload = run_page_budget_adjustment_loop(paths=paths)
                if not payload.get("completion_contract_satisfied", False):
                    raise RuntimeError(
                        "page_budget_adjustment_loop completion contract unsatisfied"
                    )
                current_page_budget_status = str(
                    payload.get("page_budget_status", "") or ""
                )
                current_page_budget_blocked_reason = str(
                    payload.get("blocked_reason", "") or ""
                )
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="page_budget_adjustment_loop",
                    status=current_page_budget_status or "blocked",
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=[
                        "Resume reran page-budget adjustment from refreshed compile outputs.",
                    ],
                    output_files=payload["output_files"],
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                output_files_by_subflow["page_budget_adjustment_loop"] = payload[
                    "output_files"
                ]
                _persist_resume_progress(
                    paths=paths,
                    subflow_states=subflow_states,
                    last_subflow_id="page_budget_adjustment_loop",
                    output_files_by_subflow=output_files_by_subflow,
                )
                if current_page_budget_status != "completed":
                    final_reason = (
                        current_page_budget_blocked_reason
                        or "page_budget_adjustment_loop_blocked"
                    )
                    status_payload, _ = _persist_resume_terminal(
                        paths=paths,
                        request_payload=request_payload,
                        subflow_states=subflow_states,
                        final_success=False,
                        final_published=False,
                        final_reason=final_reason,
                        current_content_review_patch_contract_path=current_content_review_patch_contract_path,
                        current_promote_status=current_promote_status,
                        current_promote_blocked_reason=current_promote_blocked_reason,
                        current_page_budget_status=current_page_budget_status,
                        current_page_budget_blocked_reason=current_page_budget_blocked_reason,
                    )
                    return _result_payload(
                        paths=paths,
                        status_payload=status_payload,
                        reason=final_reason,
                        success=False,
                        published=False,
                    )
            except Exception as exc:
                error_text = str(exc).strip()
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="page_budget_adjustment_loop",
                    status="failed",
                    inputs_ready=_page_budget_failure_inputs_ready(error_text),
                    outputs_present=False,
                    implemented=True,
                    notes=[
                        "page_budget_adjustment_loop resume failed before completion: "
                        + error_text,
                    ],
                    output_files=[],
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                raise RuntimeError(error_text) from exc

        if should_run("light_content_review"):
            started_at = utc_now_iso()
            try:
                materialize_light_content_review_bundle(paths=paths)
                payload = run_light_content_review(paths=paths)
                if not payload.get("completion_contract_satisfied", False):
                    raise RuntimeError("light_content_review completion contract unsatisfied")
                current_light_content_review_status = str(
                    payload.get("light_content_review_status", "") or ""
                )
                current_light_content_review_blocked_reason = str(
                    payload.get("blocked_reason", "") or ""
                )
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="light_content_review",
                    status=current_light_content_review_status or "blocked",
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=[
                        "Resume reran light content review after page-budget adjustment.",
                    ],
                    output_files=payload["output_files"],
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                output_files_by_subflow["light_content_review"] = payload[
                    "output_files"
                ]
                _persist_resume_progress(
                    paths=paths,
                    subflow_states=subflow_states,
                    last_subflow_id="light_content_review",
                    output_files_by_subflow=output_files_by_subflow,
                )
                if current_light_content_review_status != "completed":
                    final_reason = (
                        current_light_content_review_blocked_reason
                        or "light_content_review_blocked"
                    )
                    status_payload, _ = _persist_resume_terminal(
                        paths=paths,
                        request_payload=request_payload,
                        subflow_states=subflow_states,
                        final_success=False,
                        final_published=False,
                        final_reason=final_reason,
                        current_content_review_patch_contract_path=current_content_review_patch_contract_path,
                        current_promote_status=current_promote_status,
                        current_promote_blocked_reason=current_promote_blocked_reason,
                        current_page_budget_status=current_page_budget_status,
                        current_page_budget_blocked_reason=current_page_budget_blocked_reason,
                        current_light_content_review_status=current_light_content_review_status,
                        current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
                    )
                    return _result_payload(
                        paths=paths,
                        status_payload=status_payload,
                        reason=final_reason,
                        success=False,
                        published=False,
                    )
            except Exception as exc:
                error_text = str(exc).strip()
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="light_content_review",
                    status="failed",
                    inputs_ready=_light_content_review_failure_inputs_ready(error_text),
                    outputs_present=False,
                    implemented=True,
                    notes=[
                        "light_content_review resume failed before completion: "
                        + error_text,
                    ],
                    output_files=[],
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                raise RuntimeError(error_text) from exc

        if should_run("render_capture"):
            started_at = utc_now_iso()
            try:
                materialize_render_capture_bundle(paths=paths)
                payload = run_render_capture(paths=paths)
                if not payload.get("completion_contract_satisfied", False):
                    raise RuntimeError("render_capture completion contract unsatisfied")
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="render_capture",
                    status=str(payload.get("render_status", "") or "completed"),
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=["Resume reran render capture from the current PDF."],
                    output_files=payload["output_files"],
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                output_files_by_subflow["render_capture"] = payload["output_files"]
                _persist_resume_progress(
                    paths=paths,
                    subflow_states=subflow_states,
                    last_subflow_id="render_capture",
                    output_files_by_subflow=output_files_by_subflow,
                )
            except Exception as exc:
                error_text = str(exc).strip()
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="render_capture",
                    status="failed",
                    inputs_ready=_render_capture_failure_inputs_ready(error_text),
                    outputs_present=False,
                    implemented=True,
                    notes=["render_capture resume failed before completion: " + error_text],
                    output_files=[],
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                raise RuntimeError(error_text) from exc

        if should_run("pdf_review"):
            started_at = utc_now_iso()
            try:
                materialize_pdf_review_bundle(paths=paths)
                payload = run_pdf_review(paths=paths)
                if not payload.get("completion_contract_satisfied", False):
                    raise RuntimeError("pdf_review completion contract unsatisfied")
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="pdf_review",
                    status="completed",
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=["Resume reran PDF review from render-capture outputs."],
                    output_files=payload["output_files"],
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                output_files_by_subflow["pdf_review"] = payload["output_files"]
                _persist_resume_progress(
                    paths=paths,
                    subflow_states=subflow_states,
                    last_subflow_id="pdf_review",
                    output_files_by_subflow=output_files_by_subflow,
                )
            except Exception as exc:
                error_text = str(exc).strip()
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="pdf_review",
                    status="failed",
                    inputs_ready=_pdf_review_failure_inputs_ready(error_text),
                    outputs_present=False,
                    implemented=True,
                    notes=["pdf_review resume failed before completion: " + error_text],
                    output_files=[],
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                raise RuntimeError(error_text) from exc

        if should_run("route_audit"):
            started_at = utc_now_iso()
            try:
                materialize_route_audit_bundle(paths=paths)
                payload = run_route_audit(paths=paths)
                if not payload.get("completion_contract_satisfied", False):
                    raise RuntimeError("route_audit completion contract unsatisfied")
                current_route_audit_path = str(
                    payload.get("route_audit_path", "") or ""
                )
                current_publish_bundle_path = str(
                    payload.get("publish_bundle_path", "") or ""
                )
                current_route_audit_status = str(
                    payload.get("route_audit_status", "") or "completed"
                )
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="route_audit",
                    status="completed",
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=["Resume reran route audit from the frozen PDF-review lineage."],
                    output_files=payload["output_files"],
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                output_files_by_subflow["route_audit"] = payload["output_files"]
                _persist_resume_progress(
                    paths=paths,
                    subflow_states=subflow_states,
                    last_subflow_id="route_audit",
                    output_files_by_subflow=output_files_by_subflow,
                )
            except Exception as exc:
                error_text = str(exc).strip()
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="route_audit",
                    status="failed",
                    inputs_ready=_route_audit_failure_inputs_ready(error_text),
                    outputs_present=False,
                    implemented=True,
                    notes=["route_audit resume failed before completion: " + error_text],
                    output_files=[],
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                raise RuntimeError(error_text) from exc

        if should_run("gate_results_publish_status"):
            started_at = utc_now_iso()
            try:
                payload = run_publish_gate(paths=paths)
                if not payload.get("completion_contract_satisfied", False):
                    raise RuntimeError(
                        "gate_results_publish_status completion contract unsatisfied"
                    )
                gate_output_files = list(payload.get("output_files", []))
                gate_output_files.extend(
                    [str(paths["status_path"]), str(paths["audit_path"])]
                )
                current_publish_gate_path = str(
                    payload.get("publish_gate_path", "") or ""
                )
                current_gate_decision = str(payload.get("gate_decision", "") or "")
                current_publish_blocked_reason = (
                    str(payload.get("reason", "") or "")
                    if current_gate_decision == "publish_blocked"
                    else ""
                )
                current_publish_blocking_issue_count = int(
                    payload.get("publish_blocking_issue_count", 0) or 0
                )
                final_success = bool(payload.get("published", False))
                final_published = bool(payload.get("published", False))
                final_reason = (
                    str(payload.get("reason", "") or "").strip()
                    or PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY
                )
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="gate_results_publish_status",
                    status="completed",
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=[
                        "Resume reran the final publish gate from the route-audit publish bundle.",
                    ],
                    output_files=gate_output_files,
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                output_files_by_subflow["gate_results_publish_status"] = gate_output_files
                _persist_resume_progress(
                    paths=paths,
                    subflow_states=subflow_states,
                    last_subflow_id="gate_results_publish_status",
                    output_files_by_subflow=output_files_by_subflow,
                )
            except Exception as exc:
                error_text = str(exc).strip()
                error_text += _cleanup_publish_gate_after_failure(paths=paths)
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="gate_results_publish_status",
                    status="failed",
                    inputs_ready=_publish_gate_failure_inputs_ready(error_text),
                    outputs_present=False,
                    implemented=True,
                    notes=[
                        "gate_results_publish_status resume failed before completion: "
                        + error_text,
                    ],
                    output_files=[],
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                raise RuntimeError(error_text) from exc
        elif should_run("route_audit"):
            final_reason = current_route_audit_status or PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY
    except Exception as exc:
        final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {str(exc).strip()}"
        final_success = False
        final_published = False
        current_publish_gate_path = ""
        current_gate_decision = ""
        current_publish_blocked_reason = ""
        current_publish_blocking_issue_count = 0

    status_payload, _ = _persist_resume_terminal(
        paths=paths,
        request_payload=request_payload,
        subflow_states=subflow_states,
        final_success=final_success,
        final_published=final_published,
        final_reason=final_reason,
        current_content_review_patch_contract_path=current_content_review_patch_contract_path,
        current_promote_status=current_promote_status,
        current_promote_blocked_reason=current_promote_blocked_reason,
        current_page_budget_status=current_page_budget_status,
        current_page_budget_blocked_reason=current_page_budget_blocked_reason,
        current_light_content_review_status=current_light_content_review_status,
        current_light_content_review_blocked_reason=current_light_content_review_blocked_reason,
        current_review_blocked_patch_record_path=current_review_blocked_patch_record_path,
        current_review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
        current_route_audit_path=current_route_audit_path,
        current_route_audit_status=current_route_audit_status,
        current_publish_bundle_path=current_publish_bundle_path,
        current_publish_gate_path=current_publish_gate_path,
        current_gate_decision=current_gate_decision,
        current_publish_blocked_reason=current_publish_blocked_reason,
        current_publish_blocking_issue_count=current_publish_blocking_issue_count,
    )
    return _result_payload(
        paths=paths,
        status_payload=status_payload,
        reason=final_reason,
        success=final_success,
        published=final_published,
        content_review_patch_contract_path=current_content_review_patch_contract_path,
        review_blocked_patch_record_path=current_review_blocked_patch_record_path,
        review_blocked_patch_contract_path=current_review_blocked_patch_contract_path,
    )


def _governance_freeze_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "governance_freeze_missing_required_field",
        "governance_freeze_invalid_core_field",
        "governance_freeze_missing_or_invalid_input",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _content_review_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "content_review_missing_required_inputs",
        "content_review_missing_or_invalid_input",
        "content_review_schema_mismatch",
        "content_review_missing_or_invalid_bundle",
        "content_review_bundle_schema_mismatch",
        "content_review_paper_plan_contract_invalid",
        "content_review_governance_input_paths_mismatch",
        "content_review_governance_summary_mismatch",
        "content_review_paper_plan_governance_input_paths_mismatch",
        "content_review_paper_plan_governance_summary_mismatch",
        "content_review_draft_grounding_paper_plan_",
        "content_review_draft_grounding_governance_input_paths_mismatch",
        "content_review_draft_grounding_governance_summary_mismatch",
        "content_review_draft_anchor_mismatch",
        "content_review_grounding_anchor_mismatch",
        "content_review_missing_grounding_section",
        "content_review_missing_section_packet_path",
        "governance_freeze_missing_required_field",
        "governance_freeze_invalid_core_field",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _content_review_patch_loop_failure_inputs_ready(error_text: str) -> bool:
    if not _content_review_failure_inputs_ready(error_text):
        return False
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "content_review_patch_loop_cleanup_failed_stale_output",
        "content_review_patch_loop_missing_required_inputs",
        "content_review_patch_loop_missing_or_invalid_input",
        "content_review_patch_loop_schema_mismatch",
        "content_review_patch_loop_full_bundle_subflow_mismatch",
        "content_review_patch_loop_full_bundle_",
        "content_review_patch_loop_invalid_review_verdict",
        "content_review_patch_loop_invalid_round_budget",
        "content_review_patch_loop_invalid_issues_structure",
        "content_review_patch_loop_governance_input_paths_mismatch",
        "content_review_patch_loop_governance_summary_mismatch",
        "content_review_patch_loop_issue_packet_path_mismatch",
        "content_review_patch_loop_review_verdict_mismatch",
        "content_review_patch_loop_issue_count_mismatch",
        "content_review_patch_loop_blocking_issue_count_mismatch",
        "content_review_patch_loop_pass_verdict_has_issues",
        "content_review_patch_loop_revise_without_issues",
        "content_review_patch_loop_reviewed_draft_path_mismatch",
        "content_review_patch_loop_reviewed_grounding_path_mismatch",
        "content_review_patch_loop_reviewed_draft_sha_mismatch",
        "content_review_patch_loop_reviewed_grounding_sha_mismatch",
        "content_review_patch_loop_writer_normalization_record_",
        "content_review_patch_contract_",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _writer_normalization_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "writer_normalization_missing_or_invalid_input",
        "writer_normalization_missing_or_invalid_bundle",
        "writer_normalization_bundle_schema_mismatch",
        "writer_normalization_bundle_boundary_mismatch",
        "writer_normalization_paper_plan_contract_invalid",
        "writer_normalization_paper_plan_payload_drift",
        "writer_normalization_writer_output_payload_drift",
        "writer_normalization_writer_raw_path_mismatch",
        "writer_normalization_writer_raw_shadow_mismatch",
        "writer_normalization_non_promotable_writer_output",
        "writer_citation_candidate_set_paper_plan_sha256_mismatch",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _citation_verification_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "citation_verification_missing_required_inputs",
        "citation_verification_missing_or_invalid_input",
        "citation_verification_schema_mismatch",
        "citation_verification_missing_or_invalid_bundle",
        "citation_verification_bundle_schema_mismatch",
        "citation_verification_governance_input_paths_mismatch",
        "citation_verification_governance_summary_mismatch",
        "citation_verification_bundle_anchor_mismatch",
        "citation_verification_paper_plan_contract_invalid",
        "citation_verification_citation_candidate_set_contract_invalid",
        "citation_verification_allocation_candidate_unknown",
        "citation_verification_allocation_candidate_ineligible",
        "citation_verification_body_citations_not_section_eligible",
        "citation_verification_paper_plan_path_mismatch",
        "citation_verification_paper_plan_sha256_mismatch",
        "citation_verification_grounding_paper_plan_path_mismatch",
        "citation_verification_grounding_paper_plan_sha256_mismatch",
        "citation_verification_grounding_citation_candidate_set_path_mismatch",
        "citation_verification_grounding_citation_candidate_set_sha256_mismatch",
        "citation_verification_grounding_citation_ids_mismatch",
        "citation_verification_normalization_record_",
        "citation_verification_writer_normalization_bundle_",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _artifact_planning_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "artifact_planning_missing_or_invalid_input",
        "artifact_planning_schema_mismatch",
        "governance_freeze_missing_required_field",
        "governance_freeze_invalid_core_field",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _hash_refresh_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "missing_or_invalid_required_hash_refresh_input",
        "hash_refresh_artifact_plan_invalid",
        "hash_refresh_paper_figure_data_artifact_plan",
        "hash_refresh_artifact_visual_qa_invalid",
        "hash_refresh_artifact_visual_asset_invalid",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _promote_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "promote_missing_required_inputs",
        "promote_missing_or_invalid_input",
        "promote_schema_mismatch",
        "promote_missing_or_invalid_bundle",
        "promote_bundle_schema_mismatch",
        "promote_governance_input_paths_mismatch",
        "promote_governance_summary_mismatch",
        "promote_review_verdict_mismatch",
        "promote_invalid_review_counts",
        "promote_invalid_review_issues_structure",
        "promote_invalid_citation_verification_issues_structure",
        "promote_issue_count_mismatch",
        "promote_blocking_issue_count_mismatch",
        "promote_citation_verification_issue_count_mismatch",
        "promote_citation_verification_blocking_issue_count_mismatch",
        "promote_verdict_issue_packet_path_mismatch",
        "promote_pass_verdict_has_issues",
        "promote_invalid_review_verdict",
        "promote_invalid_citation_verification_verdict",
        "promote_citation_verification_pass_verdict_has_issues",
        "promote_citation_verification_needs_rebalance_without_blocking_issues",
        "promote_reviewed_draft_path_mismatch",
        "promote_reviewed_grounding_path_mismatch",
        "promote_reviewed_draft_sha_mismatch",
        "promote_reviewed_grounding_sha_mismatch",
        "promote_citation_verification_draft_path_mismatch",
        "promote_citation_verification_grounding_path_mismatch",
        "promote_citation_verification_normalization_record_path_mismatch",
        "promote_citation_verification_draft_sha_missing",
        "promote_citation_verification_grounding_sha_missing",
        "promote_citation_verification_normalization_record_sha_missing",
        "governance_freeze_missing_required_field",
        "governance_freeze_invalid_core_field",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _compile_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "compile_missing_required_inputs",
        "compile_missing_or_invalid_input",
        "compile_schema_mismatch",
        "compile_missing_or_invalid_bundle",
        "compile_bundle_schema_mismatch",
        "compile_governance_input_paths_mismatch",
        "compile_governance_summary_mismatch",
        "compile_bundle_governance_decision_mismatch",
        "compile_bundle_path_mismatch",
        "compile_bundle_source_paper_path_mismatch",
        "compile_bundle_source_paper_sha_mismatch",
        "compile_bundle_promote_record_path_mismatch",
        "compile_bundle_promote_record_sha_mismatch",
        "compile_bundle_citation_verification_verdict_path_mismatch",
        "compile_bundle_citation_verification_verdict_sha_mismatch",
        "compile_bundle_citation_verification_verdict_payload_sha_mismatch",
        "compile_bundle_citation_candidate_set_path_mismatch",
        "compile_bundle_citation_candidate_set_sha_mismatch",
        "compile_bundle_citation_candidate_set_payload_sha_mismatch",
        "compile_bundle_references_bib_output_path_mismatch",
        "compile_bundle_citation_verification_not_passed",
        "compile_bundle_citation_candidate_set_path_mismatch",
        "compile_bundle_citation_candidate_set_sha_mismatch",
        "compile_bundle_citation_markers_verdict_mismatch",
        "compile_bundle_unverified_citation_markers",
        "compile_bundle_citation_candidate_missing",
        "compile_bundle_citation_candidate_bibliography_metadata_missing",
        "compile_bundle_verified_citation_ids_mismatch",
        "compile_bundle_verified_citation_count_mismatch",
        "compile_bundle_pdf_output_path_mismatch",
        "compile_bundle_paper_tex_output_path_mismatch",
        "compile_bundle_compile_record_output_path_mismatch",
        "compile_bundle_promoted_target_sha_mismatch",
        "compile_bundle_promoted_source_draft_sha_mismatch",
        "compile_bundle_promoted_source_grounding_sha_mismatch",
        "compile_bundle_promoted_source_normalization_record_path_mismatch",
        "compile_bundle_promoted_source_normalization_record_payload_sha_mismatch",
        "compile_backend_unsupported",
        "compile_promote_record_target_path_mismatch",
        "compile_promote_record_target_sha_missing",
        "compile_promote_record_target_sha_mismatch",
        "compile_promote_record_source_draft_sha_missing",
        "compile_promote_record_source_grounding_sha_missing",
        "compile_promote_record_source_normalization_record_path_missing",
        "compile_promote_record_source_normalization_record_payload_sha_missing",
        "compile_citation_verification_not_passed",
        "compile_citation_candidate_set_path_mismatch",
        "compile_citation_candidate_set_sha_mismatch",
        "compile_citation_markers_verdict_mismatch",
        "compile_unverified_citation_markers",
        "compile_citation_candidate_missing",
        "compile_citation_candidate_bibliography_metadata_missing",
        "compile_unresolved_markdown_citation_markers",
        "compile_latex_expected_citations_missing_from_aux",
        "compile_latex_bbl_missing_after_bibtex",
        "compile_latex_failed:bibtex",
        "compile_main_visual_",
        "compile_appendix_visual_",
        "governance_freeze_missing_required_field",
        "governance_freeze_invalid_core_field",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _page_budget_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "page_budget_missing_required_inputs",
        "page_budget_missing_or_invalid_input",
        "page_budget_schema_mismatch",
        "page_budget_missing_or_invalid_bundle",
        "page_budget_bundle_schema_mismatch",
        "page_budget_round_budget_invalid",
        "page_budget_bundle_path_mismatch",
        "page_budget_bundle_compile_bundle_path_mismatch",
        "page_budget_bundle_compile_bundle_sha_mismatch",
        "page_budget_bundle_compile_record_path_mismatch",
        "page_budget_bundle_compile_record_sha_mismatch",
        "page_budget_bundle_pdf_output_path_mismatch",
        "page_budget_bundle_pdf_output_sha_mismatch",
        "page_budget_bundle_record_output_path_mismatch",
        "page_budget_bundle_paper_tex_path_mismatch",
        "page_budget_bundle_paper_tex_sha_mismatch",
        "page_budget_compile_bundle_declared_path_mismatch",
        "page_budget_compile_bundle_pdf_output_path_mismatch",
        "page_budget_compile_bundle_compile_record_output_path_mismatch",
        "page_budget_compile_record_compile_bundle_path_mismatch",
        "page_budget_compile_record_compile_bundle_sha_mismatch",
        "page_budget_compile_record_pdf_output_path_mismatch",
        "page_budget_compile_record_pdf_output_sha_mismatch",
        "page_budget_missing_or_invalid_pdf_page_count",
        "page_budget_compile_backend_unsupported",
        "page_budget_limitations_section_missing_in_tex",
        "governance_freeze_missing_required_field",
        "governance_freeze_invalid_core_field",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _light_content_review_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "light_content_review_missing_required_inputs",
        "light_content_review_missing_or_invalid_input",
        "light_content_review_schema_mismatch",
        "light_content_review_missing_or_invalid_bundle",
        "light_content_review_bundle_schema_mismatch",
        "light_content_review_round_budget_invalid",
        "light_content_review_bundle_path_mismatch",
        "light_content_review_bundle_page_budget_bundle_path_mismatch",
        "light_content_review_bundle_page_budget_bundle_sha_mismatch",
        "light_content_review_bundle_page_budget_record_path_mismatch",
        "light_content_review_bundle_page_budget_record_sha_mismatch",
        "light_content_review_bundle_compile_record_path_mismatch",
        "light_content_review_bundle_compile_record_sha_mismatch",
        "light_content_review_bundle_paper_path_mismatch",
        "light_content_review_bundle_paper_sha_mismatch",
        "light_content_review_bundle_content_review_verdict_path_mismatch",
        "light_content_review_bundle_content_review_verdict_sha_mismatch",
        "light_content_review_bundle_reviewed_grounding_path_mismatch",
        "light_content_review_bundle_reviewed_grounding_sha_mismatch",
        "light_content_review_bundle_figure_cards_manifest_path_mismatch",
        "light_content_review_bundle_figure_cards_manifest_sha_mismatch",
        "light_content_review_bundle_pdf_path_mismatch",
        "light_content_review_bundle_pdf_sha_mismatch",
        "light_content_review_bundle_paper_tex_path_mismatch",
        "light_content_review_bundle_paper_tex_sha_mismatch",
        "light_content_review_bundle_verdict_output_path_mismatch",
        "light_content_review_bundle_issue_packet_output_path_mismatch",
        "light_content_review_page_budget_record_",
        "light_content_review_compile_record_",
        "light_content_review_content_review_verdict_",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _render_capture_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "render_capture_missing_required_inputs",
        "render_capture_missing_or_invalid_input",
        "render_capture_schema_mismatch",
        "render_capture_missing_or_invalid_bundle",
        "render_capture_bundle_schema_mismatch",
        "render_capture_bundle_path_mismatch",
        "render_capture_bundle_page_budget_bundle_path_mismatch",
        "render_capture_bundle_page_budget_bundle_sha_mismatch",
        "render_capture_bundle_page_budget_record_path_mismatch",
        "render_capture_bundle_page_budget_record_sha_mismatch",
        "render_capture_bundle_light_content_review_verdict_path_mismatch",
        "render_capture_bundle_light_content_review_verdict_sha_mismatch",
        "render_capture_bundle_light_content_review_issue_packet_path_mismatch",
        "render_capture_bundle_light_content_review_issue_packet_sha_mismatch",
        "render_capture_bundle_pdf_path_mismatch",
        "render_capture_bundle_pdf_sha_mismatch",
        "render_capture_bundle_render_manifest_output_path_mismatch",
        "render_capture_bundle_page_index_output_path_mismatch",
        "render_capture_bundle_page_images_dir_mismatch",
        "render_capture_page_budget_bundle_declared_path_mismatch",
        "render_capture_page_budget_bundle_pdf_output_path_mismatch",
        "render_capture_page_budget_bundle_page_budget_record_output_path_mismatch",
        "render_capture_page_budget_record_page_budget_bundle_path_mismatch",
        "render_capture_page_budget_record_page_budget_bundle_sha_mismatch",
        "render_capture_page_budget_record_pdf_output_path_mismatch",
        "render_capture_page_budget_record_pdf_output_sha_mismatch",
        "render_capture_page_budget_record_not_completed",
        "render_capture_light_content_review_",
        "render_capture_missing_or_invalid_pdf_page_count",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _pdf_review_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "pdf_review_missing_required_inputs",
        "pdf_review_missing_or_invalid_input",
        "pdf_review_schema_mismatch",
        "pdf_review_missing_or_invalid_bundle",
        "pdf_review_bundle_schema_mismatch",
        "pdf_review_bundle_path_mismatch",
        "pdf_review_bundle_render_capture_bundle_path_mismatch",
        "pdf_review_bundle_render_capture_bundle_sha_mismatch",
        "pdf_review_bundle_render_manifest_path_mismatch",
        "pdf_review_bundle_render_manifest_sha_mismatch",
        "pdf_review_bundle_page_index_path_mismatch",
        "pdf_review_bundle_page_index_sha_mismatch",
        "pdf_review_bundle_compile_record_path_mismatch",
        "pdf_review_bundle_compile_record_sha_mismatch",
        "pdf_review_bundle_pdf_path_mismatch",
        "pdf_review_bundle_pdf_sha_mismatch",
        "pdf_review_bundle_review_verdict_output_path_mismatch",
        "pdf_review_bundle_review_issue_packet_output_path_mismatch",
        "pdf_review_render_capture_bundle_declared_path_mismatch",
        "pdf_review_render_capture_bundle_render_manifest_output_path_mismatch",
        "pdf_review_render_capture_bundle_page_index_output_path_mismatch",
        "pdf_review_render_capture_bundle_pdf_path_mismatch",
        "pdf_review_render_capture_bundle_pdf_sha_mismatch",
        "pdf_review_render_capture_bundle_page_images_dir_mismatch",
        "pdf_review_render_manifest_render_capture_bundle_path_mismatch",
        "pdf_review_render_manifest_render_capture_bundle_sha_mismatch",
        "pdf_review_render_manifest_page_index_path_mismatch",
        "pdf_review_render_manifest_page_index_sha_mismatch",
        "pdf_review_render_manifest_pdf_path_mismatch",
        "pdf_review_render_manifest_pdf_sha_mismatch",
        "pdf_review_render_manifest_page_images_dir_mismatch",
        "pdf_review_compile_record_pdf_path_mismatch",
        "pdf_review_compile_record_pdf_sha_mismatch",
        "pdf_review_page_index_pdf_path_mismatch",
        "pdf_review_page_index_page_count_invalid",
        "pdf_review_render_manifest_page_count_mismatch",
        "pdf_review_pdf_page_count_mismatch",
        "pdf_review_page_index_page_rows_mismatch",
        "pdf_review_page_index_invalid_page_row_type",
        "pdf_review_page_index_page_number_out_of_range",
        "pdf_review_page_index_duplicate_page_number",
        "pdf_review_page_index_invalid_classification",
        "pdf_review_page_index_invalid_anchors",
        "pdf_review_page_index_image_path_missing_on_disk",
        "pdf_review_page_index_image_path_outside_render_dir",
        "pdf_review_page_index_image_sha_mismatch",
        "pdf_review_page_index_page_image_count_mismatch",
        "pdf_review_render_manifest_page_image_count_mismatch",
        "pdf_review_render_manifest_capture_quality_mismatch",
        "pdf_review_render_manifest_main_page_count_mismatch",
        "pdf_review_render_manifest_appendix_page_count_mismatch",
        "pdf_review_render_manifest_warnings_mismatch",
        "pdf_review_compile_record_",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _review_blocked_patch_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "review_blocked_patch_missing_required_inputs",
        "review_blocked_patch_missing_or_invalid_input",
        "review_blocked_patch_schema_mismatch",
        "review_blocked_patch_missing_or_invalid_bundle",
        "review_blocked_patch_bundle_schema_mismatch",
        "review_blocked_patch_bundle_path_mismatch",
        "review_blocked_patch_bundle_pdf_review_bundle_path_mismatch",
        "review_blocked_patch_bundle_review_verdict_path_mismatch",
        "review_blocked_patch_bundle_review_issue_packet_path_mismatch",
        "review_blocked_patch_bundle_compile_record_path_mismatch",
        "review_blocked_patch_bundle_page_budget_record_path_mismatch",
        "review_blocked_patch_bundle_paper_stage_policy_path_mismatch",
        "review_blocked_patch_bundle_paper_path_mismatch",
        "review_blocked_patch_bundle_record_output_path_mismatch",
        "review_blocked_patch_bundle_contract_output_path_mismatch",
        "review_blocked_patch_bundle_pdf_review_bundle_sha_mismatch",
        "review_blocked_patch_bundle_review_verdict_sha_mismatch",
        "review_blocked_patch_bundle_review_issue_packet_sha_mismatch",
        "review_blocked_patch_bundle_compile_record_sha_mismatch",
        "review_blocked_patch_bundle_page_budget_record_sha_mismatch",
        "review_blocked_patch_bundle_paper_stage_policy_sha_mismatch",
        "review_blocked_patch_bundle_paper_sha_mismatch",
        "review_blocked_patch_invalid_round_budget",
        "review_blocked_patch_round_budget_invalid",
        "review_blocked_patch_pdf_review_bundle_review_verdict_output_path_mismatch",
        "review_blocked_patch_pdf_review_bundle_review_issue_packet_output_path_mismatch",
        "review_blocked_patch_review_verdict_mismatch",
        "review_blocked_patch_invalid_review_verdict",
        "review_blocked_patch_issue_count_mismatch",
        "review_blocked_patch_blocking_issue_count_mismatch",
        "review_blocked_patch_blocking_issue_ids_mismatch",
        "review_blocked_patch_issue_row_count_mismatch",
        "review_blocked_patch_blocking_issue_ids_count_mismatch",
        "review_blocked_patch_blocking_issue_row_count_mismatch",
        "review_blocked_patch_blocking_issue_row_ids_mismatch",
        "review_blocked_patch_verdict_issue_packet_path_mismatch",
        "review_blocked_patch_render_capture_bundle_",
        "review_blocked_patch_render_manifest_",
        "review_blocked_patch_page_index_",
        "review_blocked_patch_compile_record_",
        "review_blocked_patch_missing_review_pdf_path",
        "review_blocked_patch_missing_review_pdf_sha",
        "review_blocked_patch_review_pdf_path_mismatch",
        "review_blocked_patch_review_pdf_sha_mismatch",
        "review_blocked_patch_missing_compile_record_pdf_output_path",
        "review_blocked_patch_missing_compile_record_pdf_output_sha",
        "review_blocked_patch_compile_record_pdf_output_path_mismatch",
        "review_blocked_patch_compile_record_pdf_output_sha_mismatch",
        "review_blocked_patch_page_budget_record_not_completed",
        "review_blocked_patch_page_budget_record_compile_record_path_mismatch",
        "review_blocked_patch_page_budget_record_compile_record_sha_mismatch",
        "review_blocked_patch_compile_record_source_paper_path_mismatch",
        "review_blocked_patch_paper_sha_mismatch",
        "review_blocked_patch_blocking_issue_missing",
        "review_blocked_patch_blocking_issue_severity_mismatch",
        "review_blocked_patch_pass_with_blocking_issues",
        "review_blocked_patch_revise_without_blocking_issues",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _route_audit_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "route_audit_missing_or_invalid_bundle",
        "route_audit_missing_or_invalid_input",
        "route_audit_bundle_schema_mismatch",
        "route_audit_schema_mismatch",
        "route_audit_frozen_publish_bundle_mismatch",
        "publish_gate_missing_required_inputs",
        "publish_gate_missing_or_invalid_input",
        "publish_gate_schema_mismatch",
        "publish_gate_missing_or_invalid_bundle",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _publish_gate_failure_inputs_ready(error_text: str) -> bool:
    normalized = str(error_text or "").strip()
    input_boundary_prefixes = (
        "publish_gate_missing_required_inputs",
        "publish_gate_missing_or_invalid_input",
        "publish_gate_schema_mismatch",
        "publish_gate_missing_or_invalid_bundle",
        "publish_gate_bundle_schema_mismatch",
        "publish_gate_bundle_path_mismatch",
        "publish_gate_bundle_review_blocked_patch_record_path_mismatch",
        "publish_gate_bundle_review_blocked_patch_record_sha_mismatch",
        "publish_gate_bundle_pdf_review_bundle_path_mismatch",
        "publish_gate_bundle_pdf_review_bundle_sha_mismatch",
        "publish_gate_bundle_review_verdict_path_mismatch",
        "publish_gate_bundle_review_verdict_sha_mismatch",
        "publish_gate_bundle_review_issue_packet_path_mismatch",
        "publish_gate_bundle_review_issue_packet_sha_mismatch",
        "publish_gate_bundle_compile_record_path_mismatch",
        "publish_gate_bundle_compile_record_sha_mismatch",
        "publish_gate_bundle_page_budget_record_path_mismatch",
        "publish_gate_bundle_page_budget_record_sha_mismatch",
        "publish_gate_bundle_reviewed_paper_path_mismatch",
        "publish_gate_bundle_reviewed_paper_sha_mismatch",
        "publish_gate_bundle_reviewed_pdf_path_mismatch",
        "publish_gate_bundle_reviewed_pdf_sha_mismatch",
        "publish_gate_bundle_review_blocked_patch_contract_path_mismatch",
        "publish_gate_bundle_review_blocked_patch_contract_sha_mismatch",
        "publish_gate_bundle_missing_contract_freeze",
        "publish_gate_bundle_contract_freeze_without_contract",
        "publish_gate_bundle_publish_gate_output_path_mismatch",
        "publish_gate_invalid_review_verdict",
        "publish_gate_review_verdict_mismatch",
        "publish_gate_review_issue_packet_review_verdict_mismatch",
        "publish_gate_record_issue_count_mismatch",
        "publish_gate_record_blocking_issue_count_mismatch",
        "publish_gate_record_blocking_issue_ids_mismatch",
        "publish_gate_record_blocking_issue_ids_count_mismatch",
        "publish_gate_pdf_review_bundle_path_mismatch",
        "publish_gate_pdf_review_bundle_sha_mismatch",
        "publish_gate_pdf_review_bundle_review_verdict_output_path_mismatch",
        "publish_gate_pdf_review_bundle_review_issue_packet_output_path_mismatch",
        "publish_gate_review_verdict_path_mismatch",
        "publish_gate_review_issue_packet_path_mismatch",
        "publish_gate_compile_record_path_mismatch",
        "publish_gate_page_budget_record_path_mismatch",
        "publish_gate_reviewed_paper_path_mismatch",
        "publish_gate_reviewed_pdf_path_mismatch",
        "publish_gate_contract_path_mismatch",
        "publish_gate_review_verdict_sha_mismatch",
        "publish_gate_review_issue_packet_sha_mismatch",
        "publish_gate_compile_record_sha_mismatch",
        "publish_gate_page_budget_record_sha_mismatch",
        "publish_gate_reviewed_paper_sha_mismatch",
        "publish_gate_reviewed_pdf_sha_mismatch",
        "publish_gate_review_verdict_pdf_path_mismatch",
        "publish_gate_issue_packet_pdf_path_mismatch",
        "publish_gate_review_verdict_pdf_sha_mismatch",
        "publish_gate_issue_packet_pdf_sha_mismatch",
        "publish_gate_compile_record_source_paper_path_mismatch",
        "publish_gate_compile_record_pdf_output_path_mismatch",
        "publish_gate_compile_record_source_paper_sha_mismatch",
        "publish_gate_compile_record_pdf_output_sha_mismatch",
        "publish_gate_page_budget_record_not_completed",
        "publish_gate_page_budget_record_compile_record_path_mismatch",
        "publish_gate_page_budget_record_compile_record_sha_mismatch",
        "publish_gate_contract_pdf_review_bundle_path_mismatch",
        "publish_gate_contract_pdf_review_bundle_sha_mismatch",
        "publish_gate_contract_review_verdict_path_mismatch",
        "publish_gate_contract_review_issue_packet_path_mismatch",
        "publish_gate_contract_compile_record_path_mismatch",
        "publish_gate_contract_page_budget_record_path_mismatch",
        "publish_gate_contract_target_paper_path_mismatch",
        "publish_gate_contract_reviewed_pdf_path_mismatch",
        "publish_gate_contract_review_verdict_sha_mismatch",
        "publish_gate_contract_review_issue_packet_sha_mismatch",
        "publish_gate_contract_compile_record_sha_mismatch",
        "publish_gate_contract_page_budget_record_sha_mismatch",
        "publish_gate_contract_target_paper_sha_mismatch",
        "publish_gate_contract_reviewed_pdf_sha_mismatch",
        "publish_gate_contract_blocking_issue_ids_mismatch",
        "publish_gate_contract_blocking_issues_mismatch",
        "publish_gate_contract_issue_handoffs_mismatch",
        "publish_gate_contract_mutation_mode_mismatch",
        "publish_gate_contract_required_followup_mismatch",
        "publish_gate_active_contract_without_record_path",
        "publish_gate_route_audit_",
        "publish_gate_pass_with_patch_required",
        "publish_gate_pass_with_blocking_issues",
        "publish_gate_pass_with_contract_path",
        "publish_gate_pass_with_active_contract",
        "publish_gate_revise_without_patch_required",
        "publish_gate_revise_without_blocking_issues",
        "publish_gate_revise_without_contract",
    )
    return not any(normalized.startswith(prefix) for prefix in input_boundary_prefixes)


def _result_payload(
    *,
    paths: dict[str, Path],
    status_payload: dict[str, Any],
    reason: str,
    success: bool = False,
    published: bool = False,
    content_review_patch_contract_path: str = "",
    review_blocked_patch_record_path: str = "",
    review_blocked_patch_contract_path: str = "",
) -> dict[str, Any]:
    status_paper_source_mode = str(
        status_payload.get("paper_source_mode", "") or ""
    ).strip()
    status_paper_path = str(status_payload.get("paper_path", "") or "").strip()
    implemented_subflows = [
        str(item)
        for item in status_payload.get("implemented_subflows", [])
        if str(item or "").strip()
    ]
    has_compiled_outputs = (
        status_paper_source_mode == "v2_compiled"
        and paths["paper_path"].exists()
        and paths["promote_record_path"].exists()
        and paths["compile_record_path"].exists()
        and paths["pdf_path"].exists()
    )
    has_promoted_canonical_paper = (
        status_paper_source_mode in {"v2_promoted_canonical_paper", "v2_compiled"}
        and paths["paper_path"].exists()
        and paths["promote_record_path"].exists()
    )
    has_reviewable_draft = (
        (
            "writer_normalization_hydration" in implemented_subflows
            or status_paper_source_mode
            in {
                "v2_planner_writer_draft",
                "v2_promoted_canonical_paper",
                "v2_compiled",
            }
        )
        and paths["paper_codex_v2_path"].exists()
        and paths["paper_codex_v2_grounding_path"].exists()
        and paths["paper_plan_path"].exists()
    )
    has_citation_outputs = (
        "citation_planning" in implemented_subflows
        and paths["citation_candidate_set_path"].exists()
        and paths["writer_draft_bundle_path"].exists()
    )
    has_citation_verification_outputs = (
        "citation_verification_rebalance" in implemented_subflows
        and paths["citation_verification_verdict_path"].exists()
        and paths["citation_rebalance_plan_path"].exists()
    )
    has_content_review_outputs = (
        (
            "content_review_full" in implemented_subflows
            or "content_review_patch_loop" in implemented_subflows
        )
        and paths["content_review_verdict_path"].exists()
        and paths["content_review_issue_packet_path"].exists()
    )
    has_page_budget_outputs = (
        "page_budget_adjustment_loop" in implemented_subflows
        and paths["page_budget_record_path"].exists()
        and paths["pdf_path"].exists()
    )
    has_light_content_review_outputs = (
        "light_content_review" in implemented_subflows
        and paths["light_content_review_verdict_path"].exists()
        and paths["light_content_review_issue_packet_path"].exists()
    )
    has_review_blocked_patch_record = (
        bool(str(review_blocked_patch_record_path or "").strip())
        and paths["review_blocked_patch_record_path"].exists()
    )
    has_review_blocked_patch_contract = (
        has_review_blocked_patch_record
        and bool(str(review_blocked_patch_contract_path or "").strip())
        and paths["review_blocked_patch_contract_path"].exists()
    )
    effective_paper_path = (
        Path(status_paper_path)
        if status_paper_path and Path(status_paper_path).exists()
        else (
            paths["paper_path"]
            if has_promoted_canonical_paper
            else (
                paths["paper_codex_v2_path"]
                if has_reviewable_draft
                else paths["paper_path"]
            )
        )
    )
    paper_source_mode = (
        status_paper_source_mode
        or (
            "v2_compiled"
            if has_compiled_outputs
            else (
                "v2_promoted_canonical_paper"
                if has_promoted_canonical_paper
                else (
                    "v2_planner_writer_draft"
                    if has_reviewable_draft
                    else "v2_scaffold"
                )
            )
        )
    )
    if not paper_source_mode:
        paper_source_mode = (
            "v2_compiled"
            if has_compiled_outputs
            else (
                "v2_promoted_canonical_paper"
                if has_promoted_canonical_paper
                else ("v2_planner_writer_draft" if has_reviewable_draft else "v2_scaffold")
            )
        )
    current_review_verdict = ""
    current_content_review_issue_count = 0
    current_content_review_blocking_issue_count = 0
    current_content_review_summary = ""
    if has_content_review_outputs:
        try:
            verdict_payload = json.loads(
                paths["content_review_verdict_path"].read_text(encoding="utf-8")
            )
        except Exception:
            verdict_payload = {}
        if isinstance(verdict_payload, dict):
            current_review_verdict = str(
                verdict_payload.get("review_verdict", "") or ""
            ).strip().lower()
            current_content_review_issue_count = int(
                verdict_payload.get("issue_count", 0) or 0
            )
            current_content_review_blocking_issue_count = int(
                verdict_payload.get("blocking_issue_count", 0) or 0
            )
            current_content_review_summary = str(
                verdict_payload.get("summary", "") or ""
            ).strip()
    current_citation_verification_verdict = ""
    if has_citation_verification_outputs:
        try:
            citation_verification_verdict_payload = json.loads(
                paths["citation_verification_verdict_path"].read_text(encoding="utf-8")
            )
        except Exception:
            citation_verification_verdict_payload = {}
        if isinstance(citation_verification_verdict_payload, dict):
            current_citation_verification_verdict = str(
                citation_verification_verdict_payload.get("review_verdict", "") or ""
            ).strip().lower()
    current_render_capture_status = str(
        status_payload.get("render_capture_status", "") or ""
    ).strip()
    current_pdf_review_status = str(
        status_payload.get("pdf_review_status", "") or ""
    ).strip()
    has_render_capture_outputs = (
        current_render_capture_status == "completed"
        and paths["render_manifest_path"].exists()
        and paths["page_index_path"].exists()
    )
    has_pdf_review_outputs = (
        current_pdf_review_status == "completed"
        and paths["pdf_review_verdict_path"].exists()
        and paths["pdf_review_issue_packet_path"].exists()
    )
    current_pdf_review_verdict = ""
    current_pdf_review_issue_count = 0
    current_pdf_review_blocking_issue_count = 0
    if has_pdf_review_outputs:
        try:
            pdf_review_verdict_payload = json.loads(
                paths["pdf_review_verdict_path"].read_text(encoding="utf-8")
            )
        except Exception:
            pdf_review_verdict_payload = {}
        if isinstance(pdf_review_verdict_payload, dict):
            current_pdf_review_verdict = str(
                pdf_review_verdict_payload.get("review_verdict", "") or ""
            ).strip().lower()
            current_pdf_review_issue_count = int(
                pdf_review_verdict_payload.get("issue_count", 0) or 0
            )
            current_pdf_review_blocking_issue_count = int(
                pdf_review_verdict_payload.get("blocking_issue_count", 0) or 0
            )
    current_page_budget_status = str(
        status_payload.get("page_budget_status", "") or ""
    ).strip()
    current_page_budget_blocked_reason = str(
        status_payload.get("page_budget_blocked_reason", "") or ""
    ).strip()
    current_page_budget_main_text_page_target = 0
    current_page_budget_actual_main_page_count = 0
    if has_page_budget_outputs:
        try:
            page_budget_record_payload = json.loads(
                paths["page_budget_record_path"].read_text(encoding="utf-8")
            )
        except Exception:
            page_budget_record_payload = {}
        if isinstance(page_budget_record_payload, dict):
            if not current_page_budget_status:
                current_page_budget_status = str(
                    page_budget_record_payload.get("page_budget_status", "") or ""
                ).strip()
            if not current_page_budget_blocked_reason:
                current_page_budget_blocked_reason = str(
                    page_budget_record_payload.get("blocked_reason", "") or ""
                ).strip()
            current_page_budget_main_text_page_target = int(
                page_budget_record_payload.get("main_text_page_target", 0) or 0
            )
            current_page_budget_actual_main_page_count = int(
                page_budget_record_payload.get("actual_main_page_count", 0) or 0
            )
    current_light_content_review_verdict = ""
    current_light_content_review_status = str(
        status_payload.get("light_content_review_status", "") or ""
    ).strip()
    current_light_content_review_blocked_reason = str(
        status_payload.get("light_content_review_blocked_reason", "") or ""
    ).strip()
    current_light_content_review_issue_count = 0
    current_light_content_review_blocking_issue_count = 0
    if has_light_content_review_outputs:
        try:
            light_content_review_verdict_payload = json.loads(
                paths["light_content_review_verdict_path"].read_text(encoding="utf-8")
            )
        except Exception:
            light_content_review_verdict_payload = {}
        if isinstance(light_content_review_verdict_payload, dict):
            current_light_content_review_verdict = str(
                light_content_review_verdict_payload.get("review_verdict", "") or ""
            ).strip().lower()
            if not current_light_content_review_status:
                current_light_content_review_status = str(
                    light_content_review_verdict_payload.get(
                        "light_content_review_status", ""
                    )
                    or ""
                ).strip()
            if not current_light_content_review_blocked_reason:
                current_light_content_review_blocked_reason = str(
                    light_content_review_verdict_payload.get("blocked_reason", "") or ""
                ).strip()
            current_light_content_review_issue_count = int(
                light_content_review_verdict_payload.get("issue_count", 0) or 0
            )
            current_light_content_review_blocking_issue_count = int(
                light_content_review_verdict_payload.get("blocking_issue_count", 0)
                or 0
            )
    route_audit_path = str(status_payload.get("route_audit_path", "") or "").strip()
    publish_bundle_path = str(status_payload.get("publish_bundle_path", "") or "").strip()
    route_audit_status = str(status_payload.get("route_audit_status", "") or "").strip()
    publish_gate_path = str(status_payload.get("publish_gate_path", "") or "").strip()
    gate_decision = str(status_payload.get("gate_decision", "") or "").strip()
    promote_status = str(status_payload.get("promote_status", "") or "").strip()
    promote_blocked_reason = str(
        status_payload.get("promote_blocked_reason", "") or ""
    ).strip()
    publish_blocked_reason = str(
        status_payload.get("publish_blocked_reason", "") or ""
    ).strip()
    publish_blocking_issue_count = int(
        status_payload.get("publish_blocking_issue_count", 0) or 0
    )
    exposed_pdf_path = str(paths["pdf_path"]) if has_compiled_outputs else ""
    (
        a_block_canonical_paths,
        a_block_compatibility_paths,
        a_block_compatibility_policy,
        a_block_dependency_audit,
    ) = _a_block_stage_io_policy(paths=paths)
    return {
        "enabled": True,
        "success": bool(success),
        "reason": str(reason or PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY),
        "project_dir": str(paths["project_dir"]),
        "paper_path": str(effective_paper_path),
        "pdf_path": exposed_pdf_path,
        "status_path": str(paths["status_path"]),
        "manifest_path": str(paths["manifest_path"]),
        "final_closure_json": str(paths["final_closure_path"]),
        "experiment_materials_handoff_json": str(
            paths["experiment_materials_handoff_path"]
        ),
        "writeup_inputs_manifest_json": str(paths["writeup_inputs_manifest_path"]),
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "paper_stage_v2_status_path": str(paths["status_path"]),
        "paper_stage_v2_audit_path": str(paths["audit_path"]),
        "paper_stage_v2_io_contract_path": str(paths["io_contract_path"]),
        "paper_stage_v2_subflow_status_path": str(paths["subflows_path"]),
        "paper_stage_v2_submission_readiness_contract_path": str(
            paths["submission_readiness_contract_path"]
        ),
        "paper_stage_v2_reference_exemplar_profile_path": str(
            paths["reference_exemplar_profile_path"]
        ),
        "paper_stage_v2_paper_stage_policy_path": str(
            paths["paper_stage_policy_path"]
        ),
        "paper_stage_v2_venue_profile_path": str(paths["venue_profile_path"]),
        "paper_stage_v2_paper_package_manifest_path": str(
            paths["paper_package_manifest_path"]
        ),
        "paper_stage_v2_paper_package_registry_path": str(
            paths["paper_package_registry_path"]
        ),
        "paper_stage_v2_paper_package_claim_graph_path": str(
            paths["paper_package_claim_graph_path"]
        ),
        "paper_stage_v2_implementation_formula_inventory_path": str(
            paths["implementation_formula_inventory_path"]
        ),
        "paper_stage_v2_a_block_canonical_paths": a_block_canonical_paths,
        "paper_stage_v2_a_block_compatibility_paths": a_block_compatibility_paths,
        "paper_stage_v2_a_block_compatibility_policy": a_block_compatibility_policy,
        "paper_stage_v2_a_block_dependency_audit": a_block_dependency_audit,
        "paper_stage_v2_artifact_plan_path": str(paths["artifact_plan_path"]),
        "paper_stage_v2_artifact_preparation_bundle_path": str(
            paths["artifact_preparation_bundle_path"]
        ),
        "paper_stage_v2_paper_package_artifact_plan_path": str(
            paths["paper_package_artifact_plan_path"]
        ),
        "paper_stage_v2_paper_figure_data_path": str(paths["paper_figure_data_path"]),
        "paper_stage_v2_figure_manifest_path": str(paths["figure_manifest_path"]),
        "paper_stage_v2_figure_review_path": str(paths["figure_review_path"]),
        "paper_stage_v2_artifact_visual_qa_path": str(paths["artifact_visual_qa_path"]),
        "paper_stage_v2_hash_refresh_bundle_path": str(paths["hash_refresh_bundle_path"])
        if Path(paths["hash_refresh_bundle_path"]).exists()
        else "",
        "paper_stage_v2_figure_cards_manifest_path": str(
            paths["figure_cards_manifest_path"]
        ),
        "paper_stage_v2_table_inventory_path": str(
            paths["writeup_inputs_table_inventory_path"]
        )
        if paths["writeup_inputs_table_inventory_path"].exists()
        else "",
        "paper_stage_v2_citation_candidate_set_path": str(
            paths["citation_candidate_set_path"]
        )
        if has_citation_outputs
        else "",
        "paper_stage_v2_citation_planning_bundle_path": str(
            paths["citation_planning_bundle_path"]
        )
        if Path(paths["citation_planning_bundle_path"]).exists()
        else "",
        "paper_stage_v2_paper_plan_path": str(paths["paper_plan_path"])
        if paths["paper_plan_path"].exists()
        else "",
        "paper_stage_v2_codex_writer_output_path": str(paths["codex_writer_output_path"])
        if paths["codex_writer_output_path"].exists()
        else "",
        "paper_stage_v2_codex_raw_draft_path": str(paths["paper_codex_v2_raw_path"])
        if paths["paper_codex_v2_raw_path"].exists()
        else "",
        "paper_stage_v2_codex_draft_path": str(paths["paper_codex_v2_path"])
        if paths["paper_codex_v2_path"].exists()
        else "",
        "paper_stage_v2_draft_grounding_path": str(
            paths["paper_codex_v2_grounding_path"]
        )
        if paths["paper_codex_v2_grounding_path"].exists()
        else "",
        "paper_stage_v2_writer_normalization_bundle_path": str(
            paths["writer_normalization_bundle_path"]
        )
        if paths["writer_normalization_bundle_path"].exists()
        else "",
        "paper_stage_v2_writer_normalization_record_path": str(
            paths["writer_normalization_record_path"]
        )
        if paths["writer_normalization_record_path"].exists()
        else "",
        "paper_stage_v2_writer_normalization_preview_tex_path": str(
            paths["writer_normalization_preview_tex_path"]
        )
        if paths["writer_normalization_preview_tex_path"].exists()
        else "",
        "paper_stage_v2_citation_verification_verdict": (
            current_citation_verification_verdict
            if has_citation_verification_outputs
            else ""
        ),
        "paper_stage_v2_citation_verification_verdict_path": str(
            paths["citation_verification_verdict_path"]
        )
        if has_citation_verification_outputs
        else "",
        "paper_stage_v2_citation_rebalance_plan_path": str(
            paths["citation_rebalance_plan_path"]
        )
        if has_citation_verification_outputs
        else "",
        "paper_stage_v2_promote_record_path": str(paths["promote_record_path"])
        if has_promoted_canonical_paper
        else "",
        "paper_stage_v2_compile_record_path": str(paths["compile_record_path"])
        if has_compiled_outputs
        else "",
        "paper_stage_v2_page_budget_record_path": str(paths["page_budget_record_path"])
        if has_page_budget_outputs
        else "",
        "paper_stage_v2_page_budget_status": current_page_budget_status
        if has_page_budget_outputs
        else "",
        "paper_stage_v2_page_budget_blocked_reason": (
            current_page_budget_blocked_reason
        )
        if has_page_budget_outputs
        else "",
        "paper_stage_v2_page_budget_main_text_page_target": (
            current_page_budget_main_text_page_target
        )
        if has_page_budget_outputs
        else 0,
        "paper_stage_v2_page_budget_actual_main_page_count": (
            current_page_budget_actual_main_page_count
        )
        if has_page_budget_outputs
        else 0,
        "paper_stage_v2_light_content_review_verdict": (
            current_light_content_review_verdict
        )
        if has_light_content_review_outputs
        else "",
        "paper_stage_v2_light_content_review_verdict_path": str(
            paths["light_content_review_verdict_path"]
        )
        if has_light_content_review_outputs
        else "",
        "paper_stage_v2_light_content_review_issue_packet_path": str(
            paths["light_content_review_issue_packet_path"]
        )
        if has_light_content_review_outputs
        else "",
        "paper_stage_v2_light_content_review_status": (
            current_light_content_review_status
        )
        if has_light_content_review_outputs
        else "",
        "paper_stage_v2_light_content_review_blocked_reason": (
            current_light_content_review_blocked_reason
        )
        if has_light_content_review_outputs
        else "",
        "paper_stage_v2_light_content_review_issue_count": (
            current_light_content_review_issue_count
        )
        if has_light_content_review_outputs
        else 0,
        "paper_stage_v2_light_content_review_blocking_issue_count": (
            current_light_content_review_blocking_issue_count
        )
        if has_light_content_review_outputs
        else 0,
        "paper_stage_v2_render_capture_status": current_render_capture_status,
        "paper_stage_v2_render_manifest_path": str(paths["render_manifest_path"])
        if has_render_capture_outputs
        else "",
        "paper_stage_v2_page_index_path": str(paths["page_index_path"])
        if has_render_capture_outputs
        else "",
        "paper_stage_v2_render_page_images_dir": str(paths["render_page_images_dir"])
        if has_render_capture_outputs
        else "",
        "paper_stage_v2_pdf_review_status": current_pdf_review_status,
        "paper_stage_v2_pdf_review_verdict": current_pdf_review_verdict
        if has_pdf_review_outputs
        else "",
        "paper_stage_v2_pdf_review_verdict_path": str(paths["pdf_review_verdict_path"])
        if has_pdf_review_outputs
        else "",
        "paper_stage_v2_pdf_review_issue_packet_path": str(
            paths["pdf_review_issue_packet_path"]
        )
        if has_pdf_review_outputs
        else "",
        "paper_stage_v2_pdf_review_issue_count": current_pdf_review_issue_count
        if has_pdf_review_outputs
        else 0,
        "paper_stage_v2_pdf_review_blocking_issue_count": (
            current_pdf_review_blocking_issue_count
        )
        if has_pdf_review_outputs
        else 0,
        "paper_stage_v2_content_review_verdict": current_review_verdict
        if has_content_review_outputs
        else "",
        "paper_stage_v2_content_review_verdict_path": str(
            paths["content_review_verdict_path"]
        )
        if has_content_review_outputs
        else "",
        "paper_stage_v2_content_review_issue_packet_path": str(
            paths["content_review_issue_packet_path"]
        )
        if has_content_review_outputs
        else "",
        "paper_stage_v2_content_review_issue_count": (
            current_content_review_issue_count
        )
        if has_content_review_outputs
        else 0,
        "paper_stage_v2_content_review_blocking_issue_count": (
            current_content_review_blocking_issue_count
        )
        if has_content_review_outputs
        else 0,
        "paper_stage_v2_content_review_summary": current_content_review_summary
        if has_content_review_outputs
        else "",
        "paper_stage_v2_content_review_patch_contract_path": str(
            content_review_patch_contract_path or ""
        )
        if has_content_review_outputs
        and current_review_verdict == "revise"
        and str(content_review_patch_contract_path or "").strip()
        else "",
        "paper_stage_v2_promote_status": promote_status,
        "paper_stage_v2_promote_blocked_reason": promote_blocked_reason,
        "paper_stage_v2_review_blocked_patch_record_path": str(
            review_blocked_patch_record_path or ""
        )
        if has_review_blocked_patch_record
        else "",
        "paper_stage_v2_review_blocked_patch_contract_path": str(
            review_blocked_patch_contract_path or ""
        )
        if has_review_blocked_patch_contract
        else "",
        "paper_source_mode": paper_source_mode,
        "paper_stage_v2_route_audit_path": route_audit_path,
        "paper_stage_v2_publish_bundle_path": publish_bundle_path,
        "paper_stage_v2_route_audit_status": route_audit_status,
        "paper_stage_v2_publish_gate_path": publish_gate_path,
        "paper_stage_v2_gate_decision": gate_decision,
        "paper_stage_v2_publish_blocked_reason": publish_blocked_reason,
        "paper_stage_v2_publish_blocking_issue_count": publish_blocking_issue_count,
        "paper_stage_v2_terminal_report": dict(
            status_payload.get("terminal_report", {})
        )
        if isinstance(status_payload.get("terminal_report", {}), dict)
        else {},
        "published": bool(published),
        "paper_stage_v2_counts": status_payload.get("counts", {}),
        "paper_stage_v2_business_subflow_count": len(BUSINESS_SUBFLOW_SPECS),
    }


def _write_fail_closed_manifest(
    *,
    paths: dict[str, Path],
    request_payload: dict[str, Any],
    status_payload: dict[str, Any],
    reason: str,
    content_review_patch_contract_path: str = "",
    review_blocked_patch_record_path: str = "",
    review_blocked_patch_contract_path: str = "",
    route_audit_path: str = "",
    route_audit_status: str = "",
    publish_bundle_path: str = "",
    publish_gate_path: str = "",
    gate_decision: str = "",
    publish_blocked_reason: str = "",
    publish_blocking_issue_count: int = 0,
) -> None:
    manifest_payload = _manifest_payload(paths=paths, request_payload=request_payload)
    has_compiled_outputs = (
        str(status_payload.get("paper_source_mode", "") or "").strip() == "v2_compiled"
        and paths["compile_record_path"].exists()
        and paths["pdf_path"].exists()
    )
    manifest_payload["success"] = False
    manifest_payload["reason"] = str(reason or PAPER_STAGE_V2_REASON_FAIL_CLOSED)
    manifest_payload["published"] = bool(status_payload.get("published", False))
    manifest_payload["status"] = "fail_closed"
    manifest_payload["current_phase"] = str(
        status_payload.get("current_phase", "") or ""
    )
    manifest_payload["paper_path"] = str(
        status_payload.get("paper_path", "") or manifest_payload.get("paper_path", "")
    )
    manifest_payload["pdf_path"] = str(paths["pdf_path"]) if has_compiled_outputs else ""
    manifest_payload["paper_source_mode"] = str(
        status_payload.get("paper_source_mode", "") or "v2_scaffold"
    )
    manifest_payload["implemented_subflows"] = [
        str(item)
        for item in status_payload.get("implemented_subflows", [])
        if str(item or "").strip()
    ]
    manifest_payload["counts"] = (
        dict(status_payload.get("counts", {}))
        if isinstance(status_payload.get("counts", {}), dict)
        else {}
    )
    manifest_payload["terminal_report"] = (
        dict(status_payload.get("terminal_report", {}))
        if isinstance(status_payload.get("terminal_report", {}), dict)
        else {}
    )
    manifest_payload["notes"] = list(status_payload.get("notes", [])) + [
        "Fail-closed manifest written from final runner state."
    ]

    if paths["content_review_verdict_path"].exists() and paths["content_review_issue_packet_path"].exists():
        manifest_payload["content_review_outputs"] = {
            "content_review_full_bundle_path": str(
                paths["content_review_full_bundle_path"]
            ),
            "content_review_bundle_path": str(paths["content_review_bundle_path"]),
            "content_review_verdict_path": str(paths["content_review_verdict_path"]),
            "content_review_issue_packet_path": str(
                paths["content_review_issue_packet_path"]
            ),
            "content_review_patch_contract_path": str(
                content_review_patch_contract_path or ""
            ),
        }
    if paths["citation_verification_verdict_path"].exists() and paths["citation_rebalance_plan_path"].exists():
        manifest_payload["citation_verification_outputs"] = {
            "citation_verification_bundle_path": str(
                paths["citation_verification_bundle_path"]
            ),
            "citation_verification_verdict_path": str(
                paths["citation_verification_verdict_path"]
            ),
            "citation_rebalance_plan_path": str(paths["citation_rebalance_plan_path"]),
        }
    if paths["citation_candidate_set_path"].exists():
        manifest_payload["citation_outputs"] = {
            "citation_planning_bundle_path": str(paths["citation_planning_bundle_path"]),
            "citation_candidate_set_path": str(paths["citation_candidate_set_path"]),
            "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"])
            if paths["writer_draft_bundle_path"].exists()
            else "",
            "writer_normalization_bundle_path": str(
                paths["writer_normalization_bundle_path"]
            )
            if paths["writer_normalization_bundle_path"].exists()
            else "",
        }
    promote_status = str(status_payload.get("promote_status", "") or "").strip()
    if promote_status or paths["promote_record_path"].exists():
        manifest_payload["promote_outputs"] = _promote_outputs_payload(
            paths=paths,
            promote_status=promote_status,
            blocked_reason=str(
                status_payload.get("promote_blocked_reason", "") or ""
            ).strip(),
            promote_record_path=(
                str(paths["promote_record_path"])
                if paths["promote_record_path"].exists()
                else ""
            ),
        )
    if has_compiled_outputs:
        manifest_payload["compile_outputs"] = {
            "compile_bundle_path": str(paths["compile_bundle_path"]),
            "compile_record_path": str(paths["compile_record_path"]),
            "pdf_path": str(paths["pdf_path"]),
            "paper_tex_path": str(paths["paper_tex_path"])
            if paths["paper_tex_path"].exists()
            else "",
        }
    if paths["page_budget_record_path"].exists():
        try:
            page_budget_record_payload = json.loads(
                paths["page_budget_record_path"].read_text(encoding="utf-8")
            )
        except Exception:
            page_budget_record_payload = {}
        manifest_payload["page_budget_outputs"] = {
            "page_budget_bundle_path": str(paths["page_budget_bundle_path"]),
            "page_budget_record_path": str(paths["page_budget_record_path"]),
            "page_budget_status": str(
                page_budget_record_payload.get("page_budget_status", "") or ""
            ),
            "blocked_reason": str(
                page_budget_record_payload.get("blocked_reason", "") or ""
            ),
            "main_text_page_target": int(
                page_budget_record_payload.get("main_text_page_target", 0) or 0
            ),
            "actual_main_page_count": int(
                page_budget_record_payload.get("actual_main_page_count", 0) or 0
            ),
        }
    if paths["light_content_review_verdict_path"].exists() and paths[
        "light_content_review_issue_packet_path"
    ].exists():
        try:
            light_content_review_verdict_payload = json.loads(
                paths["light_content_review_verdict_path"].read_text(encoding="utf-8")
            )
        except Exception:
            light_content_review_verdict_payload = {}
        manifest_payload["light_content_review_outputs"] = {
            "light_content_review_bundle_path": str(
                paths["light_content_review_bundle_path"]
            ),
            "light_content_review_verdict_path": str(
                paths["light_content_review_verdict_path"]
            ),
            "light_content_review_issue_packet_path": str(
                paths["light_content_review_issue_packet_path"]
            ),
            "review_verdict": str(
                light_content_review_verdict_payload.get("review_verdict", "") or ""
            ),
            "light_content_review_status": str(
                light_content_review_verdict_payload.get(
                    "light_content_review_status", ""
                )
                or ""
            ),
            "blocked_reason": str(
                light_content_review_verdict_payload.get("blocked_reason", "") or ""
            ),
            "issue_count": int(
                light_content_review_verdict_payload.get("issue_count", 0) or 0
            ),
            "blocking_issue_count": int(
                light_content_review_verdict_payload.get("blocking_issue_count", 0)
                or 0
            ),
        }
    if (
        str(status_payload.get("render_capture_status", "") or "").strip()
        == "completed"
        and paths["render_manifest_path"].exists()
        and paths["page_index_path"].exists()
    ):
        try:
            render_capture_manifest_payload = json.loads(
                paths["render_manifest_path"].read_text(encoding="utf-8")
            )
        except Exception:
            render_capture_manifest_payload = {}
        manifest_payload["render_outputs"] = {
            "render_capture_bundle_path": str(paths["render_capture_bundle_path"]),
            "render_manifest_path": str(paths["render_manifest_path"]),
            "page_index_path": str(paths["page_index_path"]),
            "page_images_dir": str(paths["render_page_images_dir"]),
            "render_capture_status": str(
                status_payload.get("render_capture_status", "") or ""
            ),
            "capture_quality": str(
                render_capture_manifest_payload.get("capture_quality", "") or ""
            ),
            "warnings": list(render_capture_manifest_payload.get("warnings", [])),
        }
    if (
        str(status_payload.get("pdf_review_status", "") or "").strip() == "completed"
        and paths["pdf_review_verdict_path"].exists()
        and paths["pdf_review_issue_packet_path"].exists()
    ):
        try:
            pdf_review_verdict_payload = json.loads(
                paths["pdf_review_verdict_path"].read_text(encoding="utf-8")
            )
        except Exception:
            pdf_review_verdict_payload = {}
        manifest_payload["pdf_review_outputs"] = {
            "pdf_review_bundle_path": str(paths["pdf_review_bundle_path"]),
            "pdf_review_verdict_path": str(paths["pdf_review_verdict_path"]),
            "pdf_review_issue_packet_path": str(paths["pdf_review_issue_packet_path"]),
            "pdf_review_status": str(status_payload.get("pdf_review_status", "") or ""),
            "review_verdict": str(
                pdf_review_verdict_payload.get("review_verdict", "") or ""
            ),
            "issue_count": int(pdf_review_verdict_payload.get("issue_count", 0) or 0),
            "blocking_issue_count": int(
                pdf_review_verdict_payload.get("blocking_issue_count", 0) or 0
            ),
        }
    if review_blocked_patch_record_path or review_blocked_patch_contract_path:
        try:
            review_blocked_patch_payload = json.loads(
                paths["review_blocked_patch_record_path"].read_text(encoding="utf-8")
            )
        except Exception:
            review_blocked_patch_payload = {}
        manifest_payload["review_blocked_patch_outputs"] = {
            "review_blocked_patch_bundle_path": str(
                paths["review_blocked_patch_bundle_path"]
            ),
            "review_blocked_patch_record_path": str(
                review_blocked_patch_record_path or ""
            ),
            "review_blocked_patch_contract_path": str(
                review_blocked_patch_contract_path or ""
            ),
            "review_verdict": str(
                review_blocked_patch_payload.get("review_verdict", "") or ""
            ),
            "patch_required": bool(
                review_blocked_patch_payload.get("patch_required", False)
            ),
            "issue_count": int(
                review_blocked_patch_payload.get("issue_count", 0) or 0
            ),
            "blocking_issue_count": int(
                review_blocked_patch_payload.get("blocking_issue_count", 0) or 0
            ),
        }
    if str(route_audit_path or "").strip() or str(publish_bundle_path or "").strip():
        try:
            route_audit_payload = json.loads(
                paths["route_audit_path"].read_text(encoding="utf-8")
            )
        except Exception:
            route_audit_payload = {}
        manifest_payload["route_audit_outputs"] = {
            "route_audit_bundle_path": str(paths["route_audit_bundle_path"]),
            "route_audit_path": str(route_audit_path or "").strip(),
            "route_audit_status": str(route_audit_status or "").strip(),
            "publish_bundle_path": str(publish_bundle_path or "").strip(),
            "review_verdict": str(route_audit_payload.get("review_verdict", "") or ""),
            "patch_required": bool(route_audit_payload.get("patch_required", False)),
            "blocking_issue_count": int(
                route_audit_payload.get("blocking_issue_count", 0) or 0
            ),
        }
    if str(publish_gate_path or "").strip():
        manifest_payload["publish_outputs"] = {
            "publish_bundle_path": str(paths["publish_bundle_path"]),
            "publish_gate_path": str(publish_gate_path or "").strip(),
            "gate_decision": str(gate_decision or "").strip(),
            "reason": str(
                publish_blocked_reason
                if str(gate_decision or "").strip() == "publish_blocked"
                else status_payload.get("reason", "") or ""
            ).strip(),
            "blocking_issue_count": int(publish_blocking_issue_count or 0),
            "review_blocked_patch_contract_path": str(
                review_blocked_patch_contract_path or ""
            ).strip(),
        }

    _write_json(paths["manifest_path"], manifest_payload)


def _write_final_gate_manifest(
    *,
    paths: dict[str, Path],
    request_payload: dict[str, Any],
    status_payload: dict[str, Any],
    reason: str,
    success: bool,
    published: bool,
    content_review_patch_contract_path: str = "",
    review_blocked_patch_record_path: str = "",
    review_blocked_patch_contract_path: str = "",
    route_audit_path: str = "",
    route_audit_status: str = "",
    publish_bundle_path: str = "",
    publish_gate_path: str = "",
    gate_decision: str = "",
    publish_blocked_reason: str = "",
    publish_blocking_issue_count: int = 0,
) -> None:
    manifest_payload = _manifest_payload(paths=paths, request_payload=request_payload)
    manifest_payload["success"] = bool(success)
    manifest_payload["reason"] = str(reason or PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY)
    manifest_payload["published"] = bool(published)
    manifest_payload["status"] = str(
        status_payload.get("current_phase", "") or "partial_development"
    )
    manifest_payload["current_phase"] = str(
        status_payload.get("current_phase", "") or ""
    )
    manifest_payload["paper_path"] = str(
        status_payload.get("paper_path", "") or manifest_payload.get("paper_path", "")
    )
    manifest_payload["pdf_path"] = str(paths["pdf_path"]) if paths["pdf_path"].exists() else ""
    manifest_payload["paper_source_mode"] = str(
        status_payload.get("paper_source_mode", "") or "v2_scaffold"
    )
    manifest_payload["implemented_subflows"] = [
        str(item)
        for item in status_payload.get("implemented_subflows", [])
        if str(item or "").strip()
    ]
    manifest_payload["counts"] = (
        dict(status_payload.get("counts", {}))
        if isinstance(status_payload.get("counts", {}), dict)
        else {}
    )
    manifest_payload["terminal_report"] = (
        dict(status_payload.get("terminal_report", {}))
        if isinstance(status_payload.get("terminal_report", {}), dict)
        else {}
    )
    manifest_payload["notes"] = list(status_payload.get("notes", [])) + [
        "Final V2 publish-gate manifest written from terminal runner state."
    ]

    if paths["writeup_inputs_manifest_path"].exists():
        manifest_payload["writeup_outputs"] = {
            "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
            "paper_context_compact_path": str(paths["writeup_inputs_paper_context_path"]),
            "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
            "evidence_index_path": str(paths["writeup_inputs_evidence_index_path"]),
            "figure_inventory_path": str(paths["writeup_inputs_figure_inventory_path"]),
            "table_inventory_path": str(paths["writeup_inputs_table_inventory_path"]),
            "reference_layout_profile_path": str(
                paths["writeup_inputs_reference_layout_profile_path"]
            ),
            "section_packets_dir": str(paths["writeup_inputs_section_packets_dir"]),
            "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
            "citation_planning_bundle_path": str(
                paths["citation_planning_bundle_path"]
            ),
        }
    if paths["citation_candidate_set_path"].exists():
        manifest_payload["citation_outputs"] = {
            "citation_planning_bundle_path": str(paths["citation_planning_bundle_path"]),
            "citation_candidate_set_path": str(paths["citation_candidate_set_path"]),
            "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"])
            if paths["writer_draft_bundle_path"].exists()
            else "",
            "writer_normalization_bundle_path": str(
                paths["writer_normalization_bundle_path"]
            )
            if paths["writer_normalization_bundle_path"].exists()
            else "",
        }
    if paths["paper_plan_path"].exists():
        manifest_payload["draft_outputs"] = {
            "paper_plan_path": str(paths["paper_plan_path"]),
            "codex_writer_output_path": str(paths["codex_writer_output_path"])
            if paths["codex_writer_output_path"].exists()
            else "",
            "paper_codex_v2_raw_path": str(paths["paper_codex_v2_raw_path"])
            if paths["paper_codex_v2_raw_path"].exists()
            else "",
            "paper_codex_v2_path": str(paths["paper_codex_v2_path"]),
            "paper_codex_v2_grounding_path": str(paths["paper_codex_v2_grounding_path"]),
            "writer_normalization_record_path": str(
                paths["writer_normalization_record_path"]
            )
            if paths["writer_normalization_record_path"].exists()
            else "",
            "writer_normalization_preview_tex_path": str(
                paths["writer_normalization_preview_tex_path"]
            )
            if paths["writer_normalization_preview_tex_path"].exists()
            else "",
        }
    if paths["content_review_verdict_path"].exists() and paths["content_review_issue_packet_path"].exists():
        manifest_payload["content_review_outputs"] = {
            "content_review_full_bundle_path": str(
                paths["content_review_full_bundle_path"]
            ),
            "content_review_bundle_path": str(paths["content_review_bundle_path"]),
            "content_review_verdict_path": str(paths["content_review_verdict_path"]),
            "content_review_issue_packet_path": str(
                paths["content_review_issue_packet_path"]
            ),
            "content_review_patch_contract_path": str(
                content_review_patch_contract_path or ""
            ),
        }
    if paths["citation_verification_verdict_path"].exists() and paths["citation_rebalance_plan_path"].exists():
        manifest_payload["citation_verification_outputs"] = {
            "citation_verification_bundle_path": str(
                paths["citation_verification_bundle_path"]
            ),
            "citation_verification_verdict_path": str(
                paths["citation_verification_verdict_path"]
            ),
            "citation_rebalance_plan_path": str(paths["citation_rebalance_plan_path"]),
        }
    promote_status = str(status_payload.get("promote_status", "") or "").strip()
    if promote_status or paths["promote_record_path"].exists():
        manifest_payload["promote_outputs"] = _promote_outputs_payload(
            paths=paths,
            promote_status=promote_status,
            blocked_reason=str(
                status_payload.get("promote_blocked_reason", "") or ""
            ).strip(),
            promote_record_path=(
                str(paths["promote_record_path"])
                if paths["promote_record_path"].exists()
                else ""
            ),
        )
    if paths["compile_record_path"].exists():
        manifest_payload["compile_outputs"] = {
            "compile_bundle_path": str(paths["compile_bundle_path"]),
            "compile_record_path": str(paths["compile_record_path"]),
            "pdf_path": str(paths["pdf_path"]) if paths["pdf_path"].exists() else "",
            "paper_tex_path": str(paths["paper_tex_path"])
            if paths["paper_tex_path"].exists()
            else "",
        }
    if paths["page_budget_record_path"].exists():
        try:
            page_budget_record_payload = json.loads(
                paths["page_budget_record_path"].read_text(encoding="utf-8")
            )
        except Exception:
            page_budget_record_payload = {}
        manifest_payload["page_budget_outputs"] = {
            "page_budget_bundle_path": str(paths["page_budget_bundle_path"]),
            "page_budget_record_path": str(paths["page_budget_record_path"]),
            "page_budget_status": str(
                page_budget_record_payload.get("page_budget_status", "") or ""
            ),
            "blocked_reason": str(
                page_budget_record_payload.get("blocked_reason", "") or ""
            ),
            "main_text_page_target": int(
                page_budget_record_payload.get("main_text_page_target", 0) or 0
            ),
            "actual_main_page_count": int(
                page_budget_record_payload.get("actual_main_page_count", 0) or 0
            ),
        }
    if paths["light_content_review_verdict_path"].exists() and paths[
        "light_content_review_issue_packet_path"
    ].exists():
        try:
            light_content_review_verdict_payload = json.loads(
                paths["light_content_review_verdict_path"].read_text(encoding="utf-8")
            )
        except Exception:
            light_content_review_verdict_payload = {}
        manifest_payload["light_content_review_outputs"] = {
            "light_content_review_bundle_path": str(
                paths["light_content_review_bundle_path"]
            ),
            "light_content_review_verdict_path": str(
                paths["light_content_review_verdict_path"]
            ),
            "light_content_review_issue_packet_path": str(
                paths["light_content_review_issue_packet_path"]
            ),
            "review_verdict": str(
                light_content_review_verdict_payload.get("review_verdict", "") or ""
            ),
            "light_content_review_status": str(
                light_content_review_verdict_payload.get(
                    "light_content_review_status", ""
                )
                or ""
            ),
            "blocked_reason": str(
                light_content_review_verdict_payload.get("blocked_reason", "") or ""
            ),
            "issue_count": int(
                light_content_review_verdict_payload.get("issue_count", 0) or 0
            ),
            "blocking_issue_count": int(
                light_content_review_verdict_payload.get("blocking_issue_count", 0)
                or 0
            ),
        }
    if (
        str(status_payload.get("render_capture_status", "") or "").strip()
        == "completed"
        and paths["render_manifest_path"].exists()
        and paths["page_index_path"].exists()
    ):
        try:
            render_capture_manifest_payload = json.loads(
                paths["render_manifest_path"].read_text(encoding="utf-8")
            )
        except Exception:
            render_capture_manifest_payload = {}
        manifest_payload["render_outputs"] = {
            "render_capture_bundle_path": str(paths["render_capture_bundle_path"]),
            "render_manifest_path": str(paths["render_manifest_path"]),
            "page_index_path": str(paths["page_index_path"]),
            "page_images_dir": str(paths["render_page_images_dir"]),
            "render_capture_status": str(
                status_payload.get("render_capture_status", "") or ""
            ),
            "capture_quality": str(
                render_capture_manifest_payload.get("capture_quality", "") or ""
            ),
            "warnings": list(render_capture_manifest_payload.get("warnings", [])),
        }
    if (
        str(status_payload.get("pdf_review_status", "") or "").strip() == "completed"
        and paths["pdf_review_verdict_path"].exists()
        and paths["pdf_review_issue_packet_path"].exists()
    ):
        try:
            pdf_review_verdict_payload = json.loads(
                paths["pdf_review_verdict_path"].read_text(encoding="utf-8")
            )
        except Exception:
            pdf_review_verdict_payload = {}
        manifest_payload["pdf_review_outputs"] = {
            "pdf_review_bundle_path": str(paths["pdf_review_bundle_path"]),
            "pdf_review_verdict_path": str(paths["pdf_review_verdict_path"]),
            "pdf_review_issue_packet_path": str(paths["pdf_review_issue_packet_path"]),
            "pdf_review_status": str(status_payload.get("pdf_review_status", "") or ""),
            "review_verdict": str(
                pdf_review_verdict_payload.get("review_verdict", "") or ""
            ),
            "issue_count": int(pdf_review_verdict_payload.get("issue_count", 0) or 0),
            "blocking_issue_count": int(
                pdf_review_verdict_payload.get("blocking_issue_count", 0) or 0
            ),
        }
    if review_blocked_patch_record_path or review_blocked_patch_contract_path:
        try:
            review_blocked_patch_payload = json.loads(
                paths["review_blocked_patch_record_path"].read_text(encoding="utf-8")
            )
        except Exception:
            review_blocked_patch_payload = {}
        manifest_payload["review_blocked_patch_outputs"] = {
            "review_blocked_patch_bundle_path": str(
                paths["review_blocked_patch_bundle_path"]
            ),
            "review_blocked_patch_record_path": str(
                review_blocked_patch_record_path or ""
            ),
            "review_blocked_patch_contract_path": str(
                review_blocked_patch_contract_path or ""
            ),
            "review_verdict": str(
                review_blocked_patch_payload.get("review_verdict", "") or ""
            ),
            "patch_required": bool(
                review_blocked_patch_payload.get("patch_required", False)
            ),
            "issue_count": int(
                review_blocked_patch_payload.get("issue_count", 0) or 0
            ),
            "blocking_issue_count": int(
                review_blocked_patch_payload.get("blocking_issue_count", 0) or 0
            ),
        }
    if str(route_audit_path or "").strip() or str(publish_bundle_path or "").strip():
        try:
            route_audit_payload = json.loads(
                paths["route_audit_path"].read_text(encoding="utf-8")
            )
        except Exception:
            route_audit_payload = {}
        manifest_payload["route_audit_outputs"] = {
            "route_audit_bundle_path": str(paths["route_audit_bundle_path"]),
            "route_audit_path": str(route_audit_path or "").strip(),
            "route_audit_status": str(route_audit_status or "").strip(),
            "publish_bundle_path": str(publish_bundle_path or "").strip(),
            "review_verdict": str(route_audit_payload.get("review_verdict", "") or ""),
            "patch_required": bool(route_audit_payload.get("patch_required", False)),
            "blocking_issue_count": int(
                route_audit_payload.get("blocking_issue_count", 0) or 0
            ),
        }
    if str(publish_gate_path or "").strip():
        manifest_payload["publish_outputs"] = {
            "publish_bundle_path": str(paths["publish_bundle_path"]),
            "publish_gate_path": str(publish_gate_path or "").strip(),
            "gate_decision": str(gate_decision or "").strip(),
            "reason": str(reason or "").strip(),
            "blocking_issue_count": int(publish_blocking_issue_count or 0),
            "review_blocked_patch_contract_path": str(
                review_blocked_patch_contract_path or ""
            ).strip(),
        }

    _write_json(paths["manifest_path"], manifest_payload)


def prepare_and_run_paper_stage_v2(
    *,
    goal: str,
    hypothesis: str,
    domain: str,
    domain_metadata: dict[str, Any] | None = None,
    experiment_id: str = "",
    experiment_results: dict[str, Any] | None = None,
    final_objective_summary: dict[str, Any] | None = None,
    paper_markdown_path: str | None = None,
) -> dict[str, Any]:
    if not PaperConfig.STAGE_V2_ENABLED:
        raise RuntimeError("paper.stage_v2_enabled is false while stage_impl=multimodal_v2")
    if not PaperConfig.MULTIMODAL_ENABLED:
        raise RuntimeError(
            "paper.multimodal_enabled is false while paper.pipeline_mode=multimodal_only"
        )

    request_payload = normalize_paper_stage_v2_request(
        goal=goal,
        hypothesis=hypothesis,
        domain=domain,
        domain_metadata=domain_metadata,
        experiment_id=experiment_id,
        experiment_results=experiment_results,
        final_objective_summary=final_objective_summary,
        paper_markdown_path=paper_markdown_path,
    )
    paths = build_paper_stage_v2_paths(
        experiment_id=request_payload.get("experiment_id", ""),
        repo_root=REPO_ROOT,
        output_root=PaperConfig.STAGE_V2_OUTPUT_ROOT,
    )
    paths["_current_governance_output_files"] = []

    for key in (
        "project_dir",
        "stage_dir",
        "planner_dir",
        "inputs_dir",
        "bundles_dir",
        "reviews_dir",
        "render_dir",
        "audit_dir",
        "writeup_inputs_dir",
        "writeup_inputs_section_packets_dir",
        "copied_artifacts_dir",
        "figures_dir",
        "figure_cards_dir",
    ):
        _ensure_dir(paths[key])

    subflow_states = build_initial_subflow_states(paths)
    input_snapshot_payload = build_stage_input_snapshot(request_payload)
    input_summary_payload = build_stage_input_summary(request_payload)

    try:
        cleanup_publish_gate_outputs(paths=paths)
        cleanup_route_audit_outputs(paths=paths)
        cleanup_content_review_outputs(paths=paths)
        cleanup_citation_verification_outputs(paths=paths)
        cleanup_compile_outputs(paths=paths)
        cleanup_page_budget_outputs(paths=paths)
        cleanup_light_content_review_outputs(paths=paths)
        cleanup_render_capture_outputs(paths=paths)
        cleanup_pdf_review_outputs(paths=paths)
        cleanup_review_blocked_patch_outputs(paths=paths)
        cleanup_citation_planning_outputs(paths=paths)
        _cleanup_governance_outputs(paths=paths)
        current_content_review_patch_contract_path = ""
        current_promote_status = ""
        current_promote_blocked_reason = ""
        current_promote_record_path = ""
        current_compile_record_path = ""
        current_page_budget_record_path = ""
        current_page_budget_status = ""
        current_page_budget_blocked_reason = ""
        current_light_content_review_status = ""
        current_light_content_review_blocked_reason = ""
        current_render_capture_status = ""
        current_pdf_review_status = ""
        current_review_blocked_patch_record_path = ""
        current_review_blocked_patch_contract_path = ""
        current_route_audit_path = ""
        current_publish_bundle_path = ""
        current_route_audit_status = ""
        current_publish_gate_path = ""
        current_gate_decision = ""
        current_publish_blocked_reason = ""
        current_publish_blocking_issue_count = 0
        governance_output_files: list[str] = []
        materialized_output_files_by_subflow: dict[str, list[str]] = {}
        final_gate_success = False
        final_gate_published = False
        final_gate_reason = PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY
        _write_json(paths["request_path"], request_payload)
        _write_json(paths["input_snapshot_path"], input_snapshot_payload)
        _write_json(paths["input_summary_path"], input_summary_payload)
        _write_json(paths["final_closure_path"], request_payload.get("final_closure", {}))
        _write_json(
            paths["experiment_materials_handoff_path"],
            request_payload.get("experiment_materials_handoff", {}),
        )
        _write_placeholder_paper(paths["paper_path"])

        bootstrap_manifest = _manifest_payload(paths=paths, request_payload=request_payload)
        _write_json(paths["manifest_path"], bootstrap_manifest)
        _write_writeup_inputs_manifest(paths=paths, io_contract_path=paths["io_contract_path"])

        bootstrap_status_payload = build_status_payload(
            paths=paths,
            subflow_states=subflow_states,
            success=False,
            reason=PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY,
            published=False,
            publish_gate_path="",
            gate_decision="",
            publish_blocked_reason="",
            publish_blocking_issue_count=0,
        )
        _write_json(paths["subflows_path"], _subflows_payload(subflow_states))
        _write_json(paths["status_path"], bootstrap_status_payload)
        _write_json(
            paths["audit_path"],
            build_audit_payload(
                paths=paths,
                subflow_states=subflow_states,
                success=False,
                reason=PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY,
                status_payload=bootstrap_status_payload,
            ),
        )

        io_contract = _build_io_contract_with_governance(
            paths,
            governance_output_files=governance_output_files,
        )
        _write_json(paths["io_contract_path"], io_contract)

        for entry in io_contract.get("subflows", []):
            bundle_path = Path(str(entry.get("bundle_file", "") or "")).resolve()
            _write_json(
                bundle_path,
                    build_placeholder_bundle_payload(
                        bundle_path=bundle_path,
                        subflow_id=str(entry.get("subflow_id", "") or ""),
                        display_name=str(entry.get("display_name", "") or ""),
                        status_file=paths["subflows_path"],
                        input_dependencies=list(entry.get("input_dependencies", [])),
                        expected_outputs=list(entry.get("expected_outputs", [])),
                        conditional_input_dependencies=list(
                            entry.get("conditional_input_dependencies", [])
                        ),
                        conditional_expected_outputs=list(
                            entry.get("conditional_expected_outputs", [])
                        ),
                    ),
                )
            for extra_bundle in entry.get("auxiliary_bundle_files", []):
                extra_bundle_path = Path(str(extra_bundle or "")).resolve()
                _write_json(
                    extra_bundle_path,
                    build_placeholder_bundle_payload(
                        bundle_path=extra_bundle_path,
                        subflow_id=str(entry.get("subflow_id", "") or ""),
                        display_name=str(entry.get("display_name", "") or ""),
                        status_file=paths["subflows_path"],
                        input_dependencies=list(entry.get("input_dependencies", [])),
                        expected_outputs=list(entry.get("expected_outputs", [])),
                        conditional_input_dependencies=list(
                            entry.get("conditional_input_dependencies", [])
                        ),
                        conditional_expected_outputs=list(
                            entry.get("conditional_expected_outputs", [])
                        ),
                    ),
                )

        governance_started_at = utc_now_iso()
        try:
            governance_payloads = build_governance_freeze_payloads(
                paths=paths,
                request_payload=request_payload,
                input_snapshot_payload=input_snapshot_payload,
                input_summary_payload=input_summary_payload,
            )
            _write_json(
                paths["submission_readiness_contract_path"],
                governance_payloads["submission_readiness_contract"],
            )
            _write_json(
                paths["reference_exemplar_profile_path"],
                governance_payloads["reference_exemplar_profile"],
            )
            _write_json(
                paths["paper_stage_policy_path"],
                governance_payloads["paper_stage_policy"],
            )
            _write_json(
                paths["venue_profile_path"],
                governance_payloads["venue_profile"],
            )
            _write_json(
                paths["governance_bundle_path"],
                governance_payloads["bundle_payload"],
            )
            governance_output_files = list(governance_payloads["output_files"])
            paths["_current_governance_output_files"] = list(governance_output_files)
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="governance_freeze_input_contract_bootstrap",
                status="completed",
                inputs_ready=True,
                outputs_present=True,
                implemented=True,
                notes=[
                    "Frozen governance inputs were materialized under paper_stage_v2/inputs/ before evidence packaging.",
                    "stage_request/input_snapshot/input_summary/final_closure/experiment_materials_handoff remain trace artifacts in this round.",
                ],
                output_files=governance_output_files,
                started_at=governance_started_at,
                finished_at=utc_now_iso(),
            )
            io_contract = _build_io_contract_with_governance(
                paths,
                governance_output_files=governance_output_files,
            )
            _write_json(paths["io_contract_path"], io_contract)
        except Exception as exc:
            error_text = str(exc).strip()
            paths["_current_governance_output_files"] = []
            try:
                _cleanup_governance_outputs(paths=paths)
            except Exception as cleanup_exc:
                error_text = (
                    error_text
                    + " | governance_cleanup_failed_stale_output: "
                    + str(cleanup_exc).strip()
                )
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="governance_freeze_input_contract_bootstrap",
                status="failed",
                inputs_ready=_governance_freeze_failure_inputs_ready(error_text),
                outputs_present=False,
                implemented=True,
                notes=[
                    "governance_freeze_input_contract_bootstrap failed before completion: "
                    + error_text,
                ],
                output_files=[],
                started_at=governance_started_at,
                finished_at=utc_now_iso(),
            )
            failed_governance_io_contract = _build_io_contract_with_governance(
                paths,
                implemented_subflow_ids={
                    "governance_freeze_input_contract_bootstrap",
                },
                governance_output_files=governance_output_files,
            )
            _write_json(paths["io_contract_path"], failed_governance_io_contract)
            raise

        evidence_packaging_started_at = utc_now_iso()
        _cleanup_evidence_packaging_outputs(paths=paths)
        try:
            evidence_packaging_payloads = build_evidence_packaging_payloads(
                paths=paths,
                request_payload=request_payload,
                input_snapshot_payload=input_snapshot_payload,
                input_summary_payload=input_summary_payload,
            )
            _write_json(
                paths["paper_package_manifest_path"],
                evidence_packaging_payloads["paper_package_manifest"],
            )
            _write_json(
                paths["paper_package_registry_path"],
                evidence_packaging_payloads["paper_package_registry"],
            )
            _write_json(
                paths["paper_package_claim_graph_path"],
                evidence_packaging_payloads["paper_package_claim_graph"],
            )
            _write_json(
                paths["claim_graph_path"],
                evidence_packaging_payloads["claim_graph_mirror"],
            )
            _write_json(
                paths["implementation_formula_inventory_path"],
                evidence_packaging_payloads["implementation_formula_inventory"],
            )
            _write_json(
                paths["evidence_packaging_bundle_path"],
                evidence_packaging_payloads["bundle_payload"],
            )
            if not evidence_packaging_payloads.get("copy_contract_satisfied", False):
                copy_failures = list(
                    evidence_packaging_payloads.get("copy_contract_failures", [])
                )
                raise RuntimeError(
                    "evidence_packaging copy contract unsatisfied: "
                    + ", ".join(copy_failures[:8])
                )
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="evidence_packaging",
                status="completed",
                inputs_ready=True,
                outputs_present=True,
                implemented=True,
                notes=[
                    "Canonical paper package evidence artifacts were materialized.",
                    "Downstream paper-generation subflows are tracked explicitly by the V2 subflow ledger.",
                ],
                output_files=evidence_packaging_payloads["output_files"],
                started_at=evidence_packaging_started_at,
                finished_at=utc_now_iso(),
            )
            materialized_output_files_by_subflow["evidence_packaging"] = (
                evidence_packaging_payloads["output_files"]
            )
            io_contract = _build_io_contract_with_governance(
                paths,
                implemented_subflow_ids=set(
                    _business_subflow_ids_through("evidence_packaging")
                ),
                materialized_output_files=_materialized_output_files_through(
                    last_subflow_id="evidence_packaging",
                    output_files_by_subflow=materialized_output_files_by_subflow,
                ),
            )
            _write_json(paths["io_contract_path"], io_contract)
        except Exception as exc:
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="evidence_packaging",
                status="failed",
                inputs_ready=True,
                outputs_present=False,
                implemented=True,
                notes=[
                    f"Evidence packaging failed before completion: {str(exc).strip()}",
                ],
                output_files=[],
                started_at=evidence_packaging_started_at,
                finished_at=utc_now_iso(),
            )
            _cleanup_evidence_packaging_outputs(paths=paths)
            raise

        artifact_preparation_started_at = utc_now_iso()
        try:
            (
                subflow_states,
                materialized_output_files_by_subflow,
                _artifact_preparation_payloads,
            ) = _complete_artifact_preparation_subflow(
                paths=paths,
                subflow_states=subflow_states,
                output_files_by_subflow=materialized_output_files_by_subflow,
                started_at=artifact_preparation_started_at,
            )
            io_contract = _build_io_contract_with_governance(
                paths,
                implemented_subflow_ids=set(
                    _business_subflow_ids_through("artifact_preparation")
                ),
                materialized_output_files=_materialized_output_files_through(
                    last_subflow_id="artifact_preparation",
                    output_files_by_subflow=materialized_output_files_by_subflow,
                ),
            )
            _write_json(paths["io_contract_path"], io_contract)
        except Exception as exc:
            error_text = str(exc).strip()
            (
                subflow_states,
                materialized_output_files_by_subflow,
            ) = _mark_artifact_preparation_failed(
                paths=paths,
                subflow_states=subflow_states,
                output_files_by_subflow=materialized_output_files_by_subflow,
                started_at=artifact_preparation_started_at,
                error_text=error_text,
            )
            raise

        writeup_inputs_started_at = utc_now_iso()
        try:
            (
                subflow_states,
                materialized_output_files_by_subflow,
                _writeup_inputs_payloads,
            ) = _complete_writeup_input_materialization_subflow(
                paths=paths,
                subflow_states=subflow_states,
                output_files_by_subflow=materialized_output_files_by_subflow,
                started_at=writeup_inputs_started_at,
            )
            io_contract = _build_io_contract_with_governance(
                paths,
                implemented_subflow_ids=set(
                    _business_subflow_ids_through(
                        "writeup_input_materialization"
                    )
                ),
                materialized_output_files=_materialized_output_files_through(
                    last_subflow_id="writeup_input_materialization",
                    output_files_by_subflow=materialized_output_files_by_subflow,
                ),
            )
            _write_json(paths["io_contract_path"], io_contract)
        except Exception as exc:
            error_text = str(exc).strip()
            subflow_states = _mark_writeup_input_materialization_failed(
                paths=paths,
                subflow_states=subflow_states,
                started_at=writeup_inputs_started_at,
                error_text=error_text,
            )
            raise

        planner_started_at = utc_now_iso()
        try:
            (
                subflow_states,
                materialized_output_files_by_subflow,
                planner_payloads,
            ) = _complete_codex_planner_subflow(
                paths=paths,
                request_payload=request_payload,
                subflow_states=subflow_states,
                output_files_by_subflow=materialized_output_files_by_subflow,
                started_at=planner_started_at,
            )
        except Exception as exc:
            if isinstance(exc, _CodexPlannerStageBlocked):
                raise
            preserved_outputs = (
                list(planner_payloads.get("output_files", []))
                if "planner_payloads" in locals()
                else []
            )
            subflow_states = _mark_codex_planner_failed(
                subflow_states=subflow_states,
                started_at=planner_started_at,
                error_text=str(exc).strip(),
                preserved_outputs=preserved_outputs,
            )
            raise

        citation_planning_started_at = utc_now_iso()
        try:
            (
                subflow_states,
                materialized_output_files_by_subflow,
                citation_planning_payloads,
            ) = _complete_citation_planning_subflow(
                paths=paths,
                request_payload=request_payload,
                subflow_states=subflow_states,
                output_files_by_subflow=materialized_output_files_by_subflow,
                started_at=citation_planning_started_at,
                paper_plan_payload=planner_payloads["paper_plan"],
            )
        except Exception as exc:
            subflow_states = _mark_citation_planning_failed(
                paths=paths,
                subflow_states=subflow_states,
                output_files_by_subflow=materialized_output_files_by_subflow,
                started_at=citation_planning_started_at,
                error_text=str(exc).strip(),
            )
            raise _CitationPlanningStageError(str(exc).strip()) from exc

        writer_started_at = utc_now_iso()
        try:
            (
                subflow_states,
                materialized_output_files_by_subflow,
                writer_payloads,
            ) = _complete_codex_writer_draft_subflow(
                paths=paths,
                request_payload=request_payload,
                subflow_states=subflow_states,
                output_files_by_subflow=materialized_output_files_by_subflow,
                started_at=writer_started_at,
                paper_plan_payload=planner_payloads["paper_plan"],
            )
        except Exception as exc:
            subflow_states = _mark_codex_writer_draft_failed(
                paths=paths,
                subflow_states=subflow_states,
                output_files_by_subflow=materialized_output_files_by_subflow,
                started_at=writer_started_at,
                error_text=str(exc).strip(),
            )
            raise _CodexWriterStageError(str(exc).strip()) from exc

        writer_normalization_started_at = utc_now_iso()
        try:
            (
                subflow_states,
                materialized_output_files_by_subflow,
                writer_normalization_payloads,
            ) = _complete_writer_normalization_hydration_subflow(
                paths=paths,
                request_payload=request_payload,
                subflow_states=subflow_states,
                output_files_by_subflow=materialized_output_files_by_subflow,
                started_at=writer_normalization_started_at,
                planner_context=writer_payloads.get("writer_context"),
                paper_plan_payload=writer_payloads.get("paper_plan"),
                writer_output_payload=writer_payloads.get("writer_output"),
            )
        except Exception as exc:
            error_text = str(exc).strip()
            subflow_states = _mark_writer_normalization_hydration_failed(
                paths=paths,
                subflow_states=subflow_states,
                output_files_by_subflow=materialized_output_files_by_subflow,
                started_at=writer_normalization_started_at,
                error_text=error_text,
            )
            raise _CodexWriterStageError(error_text) from exc

        citation_verification_started_at = utc_now_iso()
        citation_verification_blocked_reason = ""
        try:
            citation_verification_payloads = run_citation_verification_rebalance(
                paths=paths
            )
            if not citation_verification_payloads.get(
                "completion_contract_satisfied", False
            ):
                raise RuntimeError(
                    "citation_verification_rebalance completion contract unsatisfied"
                )
            manifest_payload = _manifest_payload(
                paths=paths,
                request_payload=request_payload,
            )
            manifest_payload["implemented"] = False
            manifest_payload["status"] = "partial_development"
            manifest_payload["paper_path"] = str(paths["paper_codex_v2_path"])
            manifest_payload["paper_source_mode"] = "v2_planner_writer_draft"
            manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                "citation_verification_rebalance"
            )
            manifest_payload["writeup_outputs"] = {
                "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
                "paper_context_compact_path": str(
                    paths["writeup_inputs_paper_context_path"]
                ),
                "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
                "evidence_index_path": str(paths["writeup_inputs_evidence_index_path"]),
                "figure_inventory_path": str(
                    paths["writeup_inputs_figure_inventory_path"]
                ),
                "table_inventory_path": str(
                    paths["writeup_inputs_table_inventory_path"]
                ),
                "reference_layout_profile_path": str(
                    paths["writeup_inputs_reference_layout_profile_path"]
                ),
                "section_packets_dir": str(paths["writeup_inputs_section_packets_dir"]),
                "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
                "citation_planning_bundle_path": str(
                    paths["citation_planning_bundle_path"]
                ),
                "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
                "writer_normalization_bundle_path": str(
                    paths["writer_normalization_bundle_path"]
                ),
            }
            manifest_payload["draft_outputs"] = {
                "paper_plan_path": str(paths["paper_plan_path"]),
                "codex_writer_output_path": str(paths["codex_writer_output_path"]),
                "paper_codex_v2_raw_path": str(paths["paper_codex_v2_raw_path"]),
                "paper_codex_v2_path": str(paths["paper_codex_v2_path"]),
                "paper_codex_v2_grounding_path": str(
                    paths["paper_codex_v2_grounding_path"]
                ),
                "writer_normalization_record_path": str(
                    paths["writer_normalization_record_path"]
                ),
                "writer_normalization_preview_tex_path": str(
                    paths["writer_normalization_preview_tex_path"]
                ),
            }
            manifest_payload["citation_verification_outputs"] = {
                "citation_verification_bundle_path": str(
                    paths["citation_verification_bundle_path"]
                ),
                "citation_verification_verdict_path": str(
                    paths["citation_verification_verdict_path"]
                ),
                "citation_rebalance_plan_path": str(
                    paths["citation_rebalance_plan_path"]
                ),
            }
            manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Citation verification now runs as an explicit Step 10 boundary over the frozen normalized draft and candidate set before content review.",
            ]
            _write_json(paths["manifest_path"], manifest_payload)
            subflow_notes = [
                "Citation verification consumed only the frozen normalized draft, compact grounding, normalization record, paper plan, and citation candidate set.",
                "Rebalance suggestions remain bounded to add/swap/reorder operations inside the frozen candidate set.",
            ]
            if int(citation_verification_payloads.get("blocking_issue_count", 0) or 0) > 0:
                subflow_notes.append(
                    "Blocking Step 10 citation issues halted the pipeline before content review."
                )
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="citation_verification_rebalance",
                    status="blocked",
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=subflow_notes,
                    output_files=citation_verification_payloads["output_files"],
                    started_at=citation_verification_started_at,
                    finished_at=utc_now_iso(),
                )
                materialized_output_files_by_subflow[
                    "citation_verification_rebalance"
                ] = citation_verification_payloads["output_files"]
                io_contract = _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through(
                            "citation_verification_rebalance"
                        )
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="citation_verification_rebalance",
                        output_files_by_subflow=materialized_output_files_by_subflow,
                    ),
                )
                _write_json(paths["io_contract_path"], io_contract)
                blocking_issue_ids = [
                    str(issue_id)
                    for issue_id in citation_verification_payloads.get("issue_ids", [])
                    if str(issue_id).strip()
                ]
                citation_verification_blocked_reason = (
                    "citation_verification_blocking_issues:"
                    + (
                        ",".join(blocking_issue_ids)
                        if blocking_issue_ids
                        else str(
                            citation_verification_payloads.get(
                                "blocking_issue_count", 0
                            )
                        )
                    )
                )
            elif (
                citation_verification_payloads.get("review_verdict")
                == "needs_rebalance"
            ):
                subflow_notes.append(
                    "Citation rebalance issues were materialized without reopening upstream writer or planner state."
                )
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="citation_verification_rebalance",
                    status="completed",
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=subflow_notes,
                    output_files=citation_verification_payloads["output_files"],
                    started_at=citation_verification_started_at,
                    finished_at=utc_now_iso(),
                )
                materialized_output_files_by_subflow[
                    "citation_verification_rebalance"
                ] = citation_verification_payloads["output_files"]
                io_contract = _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through(
                            "citation_verification_rebalance"
                        )
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="citation_verification_rebalance",
                        output_files_by_subflow=materialized_output_files_by_subflow,
                    ),
                )
                _write_json(paths["io_contract_path"], io_contract)
            else:
                subflow_notes.append(
                    "No citation rebalance actions were required on the frozen normalized draft."
                )
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="citation_verification_rebalance",
                    status="completed",
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=subflow_notes,
                    output_files=citation_verification_payloads["output_files"],
                    started_at=citation_verification_started_at,
                    finished_at=utc_now_iso(),
                )
                materialized_output_files_by_subflow[
                    "citation_verification_rebalance"
                ] = citation_verification_payloads["output_files"]
                io_contract = _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through(
                            "citation_verification_rebalance"
                        )
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="citation_verification_rebalance",
                        output_files_by_subflow=materialized_output_files_by_subflow,
                    ),
                )
                _write_json(paths["io_contract_path"], io_contract)
        except Exception as exc:
            error_text = str(exc).strip()
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="citation_verification_rebalance",
                status="failed",
                inputs_ready=_citation_verification_failure_inputs_ready(error_text),
                outputs_present=False,
                implemented=True,
                notes=[
                    "citation_verification_rebalance failed before completion: "
                    + error_text,
                ],
                output_files=[],
                started_at=citation_verification_started_at,
                finished_at=utc_now_iso(),
            )
            failed_citation_verification_io_contract = (
                _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through("writer_normalization_hydration")
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="writer_normalization_hydration",
                        output_files_by_subflow=materialized_output_files_by_subflow,
                    ),
                )
            )
            _write_json(paths["io_contract_path"], failed_citation_verification_io_contract)
            raise _CodexWriterStageError(error_text) from exc
        if citation_verification_blocked_reason:
            raise _CodexWriterStageError(citation_verification_blocked_reason)

        content_review_full_started_at = utc_now_iso()
        try:
            content_review_full_payloads = run_content_review_full(paths=paths)
            if not content_review_full_payloads.get(
                "completion_contract_satisfied", False
            ):
                raise RuntimeError("content_review_full completion contract unsatisfied")
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="content_review_full",
                status="completed",
                inputs_ready=True,
                outputs_present=True,
                implemented=True,
                notes=[
                    "Step 11 full content review materialized the canonical verdict and actionable issue packet.",
                    "Review consumed only canonical V2 draft artifacts and stayed read-only.",
                ],
                output_files=content_review_full_payloads["output_files"],
                started_at=content_review_full_started_at,
                finished_at=utc_now_iso(),
            )
            materialized_output_files_by_subflow["content_review_full"] = (
                content_review_full_payloads["output_files"]
            )
            full_review_io_contract = _build_io_contract_with_governance(
                paths,
                implemented_subflow_ids=set(
                    _business_subflow_ids_through("content_review_full")
                ),
                materialized_output_files=_materialized_output_files_through(
                    last_subflow_id="content_review_full",
                    output_files_by_subflow=materialized_output_files_by_subflow,
                ),
            )
            _write_json(paths["io_contract_path"], full_review_io_contract)
        except Exception as exc:
            error_text = str(exc).strip()
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="content_review_full",
                status="failed",
                inputs_ready=_content_review_failure_inputs_ready(error_text),
                outputs_present=False,
                implemented=True,
                notes=[
                    "content_review_full failed before completion: " + error_text,
                ],
                output_files=[],
                started_at=content_review_full_started_at,
                finished_at=utc_now_iso(),
            )
            raise

        content_review_patch_started_at = utc_now_iso()
        try:
            content_review_patch_payloads = run_content_review_patch_loop(paths=paths)
            if not content_review_patch_payloads.get(
                "completion_contract_satisfied", False
            ):
                raise RuntimeError(
                    "content_review_patch_loop completion contract unsatisfied"
                )
            manifest_payload = _manifest_payload(
                paths=paths,
                request_payload=request_payload,
            )
            manifest_payload["implemented"] = False
            manifest_payload["status"] = "partial_development"
            manifest_payload["paper_path"] = str(paths["paper_codex_v2_path"])
            manifest_payload["paper_source_mode"] = "v2_planner_writer_draft"
            manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                "content_review_patch_loop"
            )
            manifest_payload["writeup_outputs"] = {
                "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
                "paper_context_compact_path": str(
                    paths["writeup_inputs_paper_context_path"]
                ),
                "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
                "evidence_index_path": str(paths["writeup_inputs_evidence_index_path"]),
                "figure_inventory_path": str(
                    paths["writeup_inputs_figure_inventory_path"]
                ),
                "table_inventory_path": str(
                    paths["writeup_inputs_table_inventory_path"]
                ),
                "reference_layout_profile_path": str(
                    paths["writeup_inputs_reference_layout_profile_path"]
                ),
                "section_packets_dir": str(paths["writeup_inputs_section_packets_dir"]),
                "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
                "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
                "writer_normalization_bundle_path": str(
                    paths["writer_normalization_bundle_path"]
                ),
            }
            manifest_payload["draft_outputs"] = {
                "paper_plan_path": str(paths["paper_plan_path"]),
                "codex_writer_output_path": str(paths["codex_writer_output_path"]),
                "paper_codex_v2_raw_path": str(paths["paper_codex_v2_raw_path"]),
                "paper_codex_v2_path": str(paths["paper_codex_v2_path"]),
                "paper_codex_v2_grounding_path": str(
                    paths["paper_codex_v2_grounding_path"]
                ),
                "writer_normalization_record_path": str(
                    paths["writer_normalization_record_path"]
                ),
                "writer_normalization_preview_tex_path": str(
                    paths["writer_normalization_preview_tex_path"]
                ),
            }
            manifest_payload["content_review_outputs"] = {
                "content_review_full_bundle_path": str(
                    paths["content_review_full_bundle_path"]
                ),
                "content_review_bundle_path": str(paths["content_review_bundle_path"]),
                "content_review_verdict_path": str(
                    paths["content_review_verdict_path"]
                ),
                "content_review_issue_packet_path": str(
                    paths["content_review_issue_packet_path"]
                ),
                "content_review_patch_contract_path": str(
                    content_review_patch_payloads.get("review_patch_contract_path", "")
                    or ""
                ),
            }
            manifest_payload["citation_verification_outputs"] = {
                "citation_verification_bundle_path": str(
                    paths["citation_verification_bundle_path"]
                ),
                "citation_verification_verdict_path": str(
                    paths["citation_verification_verdict_path"]
                ),
                "citation_rebalance_plan_path": str(
                    paths["citation_rebalance_plan_path"]
                ),
            }
            manifest_payload["notes"] = [
                "Partial-development manifest for paper stage V2.",
                "Evidence packaging, local plotting, writeup inputs, citation verification, explicit Step 11 full content review, and Step 12 bounded content-review auto-repair are implemented in this round.",
            ]
            _write_json(paths["manifest_path"], manifest_payload)
            patch_loop_status = str(
                content_review_patch_payloads.get("patch_loop_status", "") or ""
            ).strip() or (
                "passed"
                if not content_review_patch_payloads.get("patch_required", False)
                else "blocked"
            )
            subflow_notes = [
                "Step 12 bounded auto-repair consumed the explicit Step 11 verdict and issue packet.",
                "Safe repairs were limited to text-adjacent grounding surfaces and never changed figure/table, claim, or metric semantics.",
            ]
            if patch_loop_status == "passed":
                if int(content_review_patch_payloads.get("rounds_attempted", 0) or 0) > 0:
                    subflow_notes.append(
                        "Step 12 repaired a bounded set of review issues and re-verified pass before downstream promote."
                    )
                else:
                    subflow_notes.append(
                        "Full content review already passed, so no Step 12 mutation or patch contract was required."
                    )
            elif patch_loop_status == "exhausted":
                subflow_notes.append(
                    "Step 12 consumed its configured round budget and then materialized a residual patch contract."
                )
            else:
                subflow_notes.append(
                    "Residual content-review issues remained outside the safe Step 12 mutation scope, so a patch contract was materialized."
                )
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="content_review_patch_loop",
                status="completed" if patch_loop_status == "passed" else "blocked",
                inputs_ready=True,
                outputs_present=True,
                implemented=True,
                notes=subflow_notes,
                output_files=content_review_patch_payloads["output_files"],
                started_at=content_review_patch_started_at,
                finished_at=utc_now_iso(),
            )
            materialized_output_files_by_subflow["content_review_patch_loop"] = (
                content_review_patch_payloads["output_files"]
            )
            current_content_review_patch_contract_path = str(
                content_review_patch_payloads.get("review_patch_contract_path", "")
                or ""
            )
            content_review_refresh_required = (
                patch_loop_status == "passed"
                and int(content_review_patch_payloads.get("rounds_attempted", 0) or 0)
                > 0
            )
            if (
                not content_review_refresh_required
            ):
                pass
            content_review_io_contract = _build_io_contract_with_governance(
                paths,
                implemented_subflow_ids=set(
                    _business_subflow_ids_through("content_review_patch_loop")
                ),
                materialized_output_files=_materialized_output_files_through(
                    last_subflow_id="content_review_patch_loop",
                    output_files_by_subflow=materialized_output_files_by_subflow,
                ),
            )
            _write_json(paths["io_contract_path"], content_review_io_contract)
        except Exception as exc:
            error_text = str(exc).strip()
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="content_review_patch_loop",
                status="failed",
                inputs_ready=_content_review_patch_loop_failure_inputs_ready(
                    error_text
                ),
                outputs_present=False,
                implemented=True,
                notes=[
                    "content_review_patch_loop failed before completion: "
                    + error_text,
                ],
                output_files=[],
                started_at=content_review_patch_started_at,
                finished_at=utc_now_iso(),
            )
            raise

        if locals().get("content_review_refresh_required", False):
            refreshed_citation_verification_started_at = utc_now_iso()
            try:
                refreshed_citation_verification_payloads = (
                    run_citation_verification_rebalance(paths=paths)
                )
                if not refreshed_citation_verification_payloads.get(
                    "completion_contract_satisfied", False
                ):
                    raise RuntimeError(
                        "citation_verification_rebalance refresh after content review completion contract unsatisfied"
                    )
                refreshed_blocking_issue_count = int(
                    refreshed_citation_verification_payloads.get(
                        "blocking_issue_count", 0
                    )
                    or 0
                )
                refreshed_citation_notes = [
                    "Citation verification lineage was refreshed after Step 12 mutated reviewable draft surfaces.",
                    "The refresh revalidated the current normalized draft, grounding, normalization record, paper plan, and frozen candidate set before promote.",
                ]
                if refreshed_blocking_issue_count > 0:
                    refreshed_citation_notes.append(
                        "Post-Step-12 citation verification found blocking issues and kept downstream promote closed."
                    )
                    refreshed_citation_status = "blocked"
                else:
                    refreshed_citation_notes.append(
                        "Post-Step-12 citation verification remained satisfied after the content repair round."
                    )
                    refreshed_citation_status = "completed"
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="citation_verification_rebalance",
                    status=refreshed_citation_status,
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=refreshed_citation_notes,
                    output_files=refreshed_citation_verification_payloads[
                        "output_files"
                    ],
                    started_at=refreshed_citation_verification_started_at,
                    finished_at=utc_now_iso(),
                )
                materialized_output_files_by_subflow[
                    "citation_verification_rebalance"
                ] = refreshed_citation_verification_payloads["output_files"]
                refreshed_citation_io_contract = _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through("content_review_patch_loop")
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="content_review_patch_loop",
                        output_files_by_subflow=materialized_output_files_by_subflow,
                    ),
                )
                _write_json(paths["io_contract_path"], refreshed_citation_io_contract)
            except Exception as exc:
                refreshed_error_text = str(exc).strip()
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="citation_verification_rebalance",
                    status="failed",
                    inputs_ready=_citation_verification_failure_inputs_ready(
                        refreshed_error_text
                    ),
                    outputs_present=False,
                    implemented=True,
                    notes=[
                        "citation_verification_rebalance refresh after content_review_patch_loop failed before completion: "
                        + refreshed_error_text,
                    ],
                    output_files=[],
                    started_at=refreshed_citation_verification_started_at,
                    finished_at=utc_now_iso(),
                )
                materialized_output_files_by_subflow[
                    "citation_verification_rebalance"
                ] = []
                failed_refreshed_citation_io_contract = _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through("content_review_patch_loop")
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="content_review_patch_loop",
                        output_files_by_subflow=materialized_output_files_by_subflow,
                    ),
                )
                _write_json(
                    paths["io_contract_path"],
                    failed_refreshed_citation_io_contract,
                )
                raise _CodexWriterStageError(refreshed_error_text) from exc

        promote_completed = False
        promote_started_at = utc_now_iso()
        try:
            promote_payloads = run_promote(paths=paths)
            if promote_payloads.get("promote_status") == "completed":
                if not promote_payloads.get("completion_contract_satisfied", False):
                    raise RuntimeError("promote completion contract unsatisfied")
                manifest_payload = _manifest_payload(
                    paths=paths,
                    request_payload=request_payload,
                )
                manifest_payload["implemented"] = False
                manifest_payload["status"] = "partial_development"
                manifest_payload["paper_path"] = str(paths["paper_path"])
                manifest_payload["paper_source_mode"] = "v2_promoted_canonical_paper"
                manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                    "promote"
                )
                manifest_payload["writeup_outputs"] = {
                    "writeup_inputs_manifest_path": str(
                        paths["writeup_inputs_manifest_path"]
                    ),
                    "paper_context_compact_path": str(
                        paths["writeup_inputs_paper_context_path"]
                    ),
                    "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
                    "evidence_index_path": str(
                        paths["writeup_inputs_evidence_index_path"]
                    ),
                    "figure_inventory_path": str(
                        paths["writeup_inputs_figure_inventory_path"]
                    ),
                    "table_inventory_path": str(
                        paths["writeup_inputs_table_inventory_path"]
                    ),
                    "reference_layout_profile_path": str(
                        paths["writeup_inputs_reference_layout_profile_path"]
                    ),
                    "section_packets_dir": str(
                        paths["writeup_inputs_section_packets_dir"]
                    ),
                    "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
                    "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
                    "writer_normalization_bundle_path": str(
                        paths["writer_normalization_bundle_path"]
                    ),
                }
                manifest_payload["draft_outputs"] = {
                    "paper_plan_path": str(paths["paper_plan_path"]),
                    "codex_writer_output_path": str(paths["codex_writer_output_path"]),
                    "paper_codex_v2_raw_path": str(paths["paper_codex_v2_raw_path"]),
                    "paper_codex_v2_path": str(paths["paper_codex_v2_path"]),
                    "paper_codex_v2_grounding_path": str(
                        paths["paper_codex_v2_grounding_path"]
                    ),
                    "writer_normalization_record_path": str(
                        paths["writer_normalization_record_path"]
                    ),
                    "writer_normalization_preview_tex_path": str(
                        paths["writer_normalization_preview_tex_path"]
                    ),
                }
                manifest_payload["content_review_outputs"] = {
                    "content_review_full_bundle_path": str(
                        paths["content_review_full_bundle_path"]
                    ),
                    "content_review_bundle_path": str(paths["content_review_bundle_path"]),
                    "content_review_verdict_path": str(
                        paths["content_review_verdict_path"]
                    ),
                    "content_review_issue_packet_path": str(
                        paths["content_review_issue_packet_path"]
                    ),
                    "content_review_patch_contract_path": str(
                        current_content_review_patch_contract_path
                    ),
                }
                current_promote_status = "completed"
                current_promote_blocked_reason = ""
                current_promote_record_path = str(
                    promote_payloads.get("promote_record_path", "") or ""
                )
                manifest_payload["promote_outputs"] = _promote_outputs_payload(
                    paths=paths,
                    promote_status=current_promote_status,
                    promote_record_path=current_promote_record_path,
                )
                manifest_payload["notes"] = [
                    "Partial-development manifest for paper stage V2.",
                    "The pass-reviewed V2 draft was promoted into canonical paper.md without restoring legacy route sidecars.",
                ]
                _write_json(paths["manifest_path"], manifest_payload)
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="promote",
                    status="completed",
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=[
                        "Promote consumed only canonical V2 review outputs plus the reviewed draft artifacts.",
                        "The pass-reviewed V2 draft was promoted into canonical paper.md and recorded in promote_record.json.",
                    ],
                    output_files=promote_payloads["output_files"],
                    started_at=promote_started_at,
                    finished_at=utc_now_iso(),
                )
                materialized_output_files_by_subflow["promote"] = (
                    promote_payloads["output_files"]
                )
                promote_completed = True
                io_contract = _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through("promote")
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="promote",
                        output_files_by_subflow=materialized_output_files_by_subflow,
                    ),
                )
            else:
                blocked_reason = str(
                    promote_payloads.get("blocked_reason", "") or "promote_gate_blocked"
                ).strip()
                manifest_payload = _manifest_payload(
                    paths=paths,
                    request_payload=request_payload,
                )
                manifest_payload["implemented"] = False
                manifest_payload["status"] = "partial_development"
                manifest_payload["paper_path"] = str(paths["paper_codex_v2_path"])
                manifest_payload["paper_source_mode"] = "v2_planner_writer_draft"
                manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                    "promote"
                )
                manifest_payload["writeup_outputs"] = {
                    "writeup_inputs_manifest_path": str(
                        paths["writeup_inputs_manifest_path"]
                    ),
                    "paper_context_compact_path": str(
                        paths["writeup_inputs_paper_context_path"]
                    ),
                    "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
                    "evidence_index_path": str(
                        paths["writeup_inputs_evidence_index_path"]
                    ),
                    "figure_inventory_path": str(
                        paths["writeup_inputs_figure_inventory_path"]
                    ),
                    "table_inventory_path": str(
                        paths["writeup_inputs_table_inventory_path"]
                    ),
                    "reference_layout_profile_path": str(
                        paths["writeup_inputs_reference_layout_profile_path"]
                    ),
                    "section_packets_dir": str(
                        paths["writeup_inputs_section_packets_dir"]
                    ),
                    "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
                    "writer_draft_bundle_path": str(paths["writer_draft_bundle_path"]),
                    "writer_normalization_bundle_path": str(
                        paths["writer_normalization_bundle_path"]
                    ),
                }
                manifest_payload["draft_outputs"] = {
                    "paper_plan_path": str(paths["paper_plan_path"]),
                    "codex_writer_output_path": str(paths["codex_writer_output_path"]),
                    "paper_codex_v2_path": str(paths["paper_codex_v2_path"]),
                    "paper_codex_v2_grounding_path": str(
                        paths["paper_codex_v2_grounding_path"]
                    ),
                    "writer_normalization_record_path": str(
                        paths["writer_normalization_record_path"]
                    ),
                    "writer_normalization_preview_tex_path": str(
                        paths["writer_normalization_preview_tex_path"]
                    ),
                }
                manifest_payload["content_review_outputs"] = {
                    "content_review_full_bundle_path": str(
                        paths["content_review_full_bundle_path"]
                    ),
                    "content_review_bundle_path": str(paths["content_review_bundle_path"]),
                    "content_review_verdict_path": str(
                        paths["content_review_verdict_path"]
                    ),
                    "content_review_issue_packet_path": str(
                        paths["content_review_issue_packet_path"]
                    ),
                    "content_review_patch_contract_path": str(
                        current_content_review_patch_contract_path
                    ),
                }
                current_promote_status = "blocked"
                current_promote_blocked_reason = blocked_reason
                current_promote_record_path = ""
                final_gate_reason = blocked_reason or PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY
                manifest_payload["promote_outputs"] = _promote_outputs_payload(
                    paths=paths,
                    promote_status=current_promote_status,
                    blocked_reason=current_promote_blocked_reason,
                )
                manifest_payload["notes"] = [
                    "Partial-development manifest for paper stage V2.",
                    "Promote was reached and executed, but the canonicalization gate remained blocked in this run.",
                ]
                _write_json(paths["manifest_path"], manifest_payload)
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="promote",
                    status="blocked",
                    inputs_ready=True,
                    outputs_present=False,
                    implemented=True,
                    notes=[
                        "Promote is implemented but the canonicalization gate did not open in this run.",
                        "paper.md remains unpromoted because " + blocked_reason + ".",
                    ],
                    output_files=[],
                    started_at=promote_started_at,
                    finished_at=utc_now_iso(),
                )
            io_contract = _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through("promote")
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="promote",
                        output_files_by_subflow=materialized_output_files_by_subflow,
                    ),
                )
            _write_json(paths["io_contract_path"], io_contract)
        except Exception as exc:
            error_text = str(exc).strip()
            current_promote_status = "failed"
            current_promote_blocked_reason = ""
            current_promote_record_path = ""
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="promote",
                status="failed",
                inputs_ready=_promote_failure_inputs_ready(error_text),
                outputs_present=False,
                implemented=True,
                notes=[
                    "promote failed before completion: " + error_text,
                ],
                output_files=[],
                started_at=promote_started_at,
                finished_at=utc_now_iso(),
            )
            try:
                failed_promote_io_contract = _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through("promote")
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="promote",
                        output_files_by_subflow=materialized_output_files_by_subflow,
                    ),
                )
                _write_json(paths["io_contract_path"], failed_promote_io_contract)
            except Exception as persist_exc:
                error_text = (
                    error_text
                    + " | promote_failed_io_contract_persist_failed: "
                    + str(persist_exc).strip()
                )
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="promote",
                    status="failed",
                    inputs_ready=_promote_failure_inputs_ready(error_text),
                    outputs_present=False,
                    implemented=True,
                    notes=[
                        "promote failed before completion: " + error_text,
                    ],
                    output_files=[],
                    started_at=promote_started_at,
                    finished_at=utc_now_iso(),
                )
            else:
                materialized_output_files_by_subflow["promote"] = []
            raise RuntimeError(error_text) from exc

        if promote_completed:
            compile_started_at = utc_now_iso()
            try:
                materialize_compile_bundle(paths=paths)
                compile_payloads = run_writeup_compile(paths=paths)
                if not compile_payloads.get("completion_contract_satisfied", False):
                    raise RuntimeError("writeup_compile completion contract unsatisfied")
                compile_manifest_payload = _manifest_payload(
                    paths=paths,
                    request_payload=request_payload,
                )
                compile_manifest_payload["implemented"] = False
                compile_manifest_payload["status"] = "partial_development"
                compile_manifest_payload["paper_path"] = str(paths["paper_path"])
                compile_manifest_payload["paper_source_mode"] = "v2_compiled"
                compile_manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                    "writeup_compile"
                )
                compile_manifest_payload["writeup_outputs"] = {
                    "writeup_inputs_manifest_path": str(
                        paths["writeup_inputs_manifest_path"]
                    ),
                    "paper_context_compact_path": str(
                        paths["writeup_inputs_paper_context_path"]
                    ),
                    "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
                    "evidence_index_path": str(
                        paths["writeup_inputs_evidence_index_path"]
                    ),
                    "figure_inventory_path": str(
                        paths["writeup_inputs_figure_inventory_path"]
                    ),
                    "table_inventory_path": str(
                        paths["writeup_inputs_table_inventory_path"]
                    ),
                    "reference_layout_profile_path": str(
                        paths["writeup_inputs_reference_layout_profile_path"]
                    ),
                    "section_packets_dir": str(
                        paths["writeup_inputs_section_packets_dir"]
                    ),
                    "planner_input_bundle_path": str(
                        paths["planner_input_bundle_path"]
                    ),
                    "writer_draft_bundle_path": str(
                        paths["writer_draft_bundle_path"]
                    ),
                    "writer_normalization_bundle_path": str(
                        paths["writer_normalization_bundle_path"]
                    ),
                }
                compile_manifest_payload["draft_outputs"] = {
                    "paper_plan_path": str(paths["paper_plan_path"]),
                    "codex_writer_output_path": str(paths["codex_writer_output_path"]),
                    "paper_codex_v2_raw_path": str(paths["paper_codex_v2_raw_path"]),
                    "paper_codex_v2_path": str(paths["paper_codex_v2_path"]),
                    "paper_codex_v2_grounding_path": str(
                        paths["paper_codex_v2_grounding_path"]
                    ),
                    "writer_normalization_record_path": str(
                        paths["writer_normalization_record_path"]
                    ),
                    "writer_normalization_preview_tex_path": str(
                        paths["writer_normalization_preview_tex_path"]
                    ),
                }
                compile_manifest_payload["content_review_outputs"] = {
                    "content_review_full_bundle_path": str(
                        paths["content_review_full_bundle_path"]
                    ),
                    "content_review_bundle_path": str(
                        paths["content_review_bundle_path"]
                    ),
                    "content_review_verdict_path": str(
                        paths["content_review_verdict_path"]
                    ),
                    "content_review_issue_packet_path": str(
                        paths["content_review_issue_packet_path"]
                    ),
                    "content_review_patch_contract_path": str(
                        current_content_review_patch_contract_path
                    ),
                }
                compile_manifest_payload["promote_outputs"] = _promote_outputs_payload(
                    paths=paths,
                    promote_status="completed",
                    promote_record_path=current_promote_record_path,
                )
                compile_manifest_payload["compile_outputs"] = {
                    "compile_bundle_path": str(paths["compile_bundle_path"]),
                    "compile_record_path": str(paths["compile_record_path"]),
                    "pdf_path": str(paths["pdf_path"]),
                    "paper_tex_path": str(paths["paper_tex_path"])
                    if paths["paper_tex_path"].exists()
                    else "",
                }
                compile_manifest_payload["notes"] = [
                    "Partial-development manifest for paper stage V2.",
                    "The promoted canonical V2 paper was compiled into canonical paper.pdf without restoring old compile-route names or sidecars.",
                ]
                _write_json(paths["manifest_path"], compile_manifest_payload)
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="writeup_compile",
                    status="completed",
                    inputs_ready=True,
                    outputs_present=True,
                    implemented=True,
                    notes=[
                        "Compile consumed only canonical paper.md, promote_record.json, and the frozen compile bundle.",
                        "The compiled PDF and compile_record.json were materialized without reviving old paper_v2.* or compile_manifest outputs.",
                    ],
                    output_files=compile_payloads["output_files"],
                    started_at=compile_started_at,
                    finished_at=utc_now_iso(),
                )
                materialized_output_files_by_subflow["writeup_compile"] = (
                    compile_payloads["output_files"]
                )
                current_compile_record_path = str(
                    compile_payloads.get("compile_record_path", "") or ""
                )
                compile_io_contract = _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through("writeup_compile")
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="writeup_compile",
                        output_files_by_subflow=materialized_output_files_by_subflow,
                    ),
                )
                _write_json(paths["io_contract_path"], compile_io_contract)

                page_budget_started_at = utc_now_iso()
                try:
                    materialize_page_budget_bundle(paths=paths)
                    page_budget_payloads = run_page_budget_adjustment_loop(paths=paths)
                    if not page_budget_payloads.get(
                        "completion_contract_satisfied", False
                    ):
                        raise RuntimeError(
                            "page_budget_adjustment_loop completion contract unsatisfied"
                        )
                    if _page_budget_content_revision_required(page_budget_payloads):
                        page_budget_payloads = run_page_budget_blocked_page_fit_loop(
                            paths=paths
                        )
                    (
                        subflow_states,
                        materialized_output_files_by_subflow,
                    ) = _apply_page_fit_revalidated_subflows(
                        subflow_states=subflow_states,
                        materialized_output_files_by_subflow=(
                            materialized_output_files_by_subflow
                        ),
                        revalidated_subflows=page_budget_payloads.get(
                            "revalidated_subflows",
                            {},
                        ),
                    )
                    page_budget_manifest_payload = _manifest_payload(
                        paths=paths,
                        request_payload=request_payload,
                    )
                    page_budget_manifest_payload["implemented"] = False
                    page_budget_manifest_payload["status"] = "partial_development"
                    page_budget_manifest_payload["paper_path"] = str(paths["paper_path"])
                    page_budget_manifest_payload["paper_source_mode"] = "v2_compiled"
                    page_budget_manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                        "page_budget_adjustment_loop"
                    )
                    page_budget_manifest_payload["writeup_outputs"] = dict(
                        compile_manifest_payload.get("writeup_outputs", {})
                    )
                    page_budget_manifest_payload["draft_outputs"] = dict(
                        compile_manifest_payload.get("draft_outputs", {})
                    )
                    page_budget_manifest_payload["content_review_outputs"] = dict(
                        compile_manifest_payload.get("content_review_outputs", {})
                    )
                    page_budget_manifest_payload["promote_outputs"] = dict(
                        compile_manifest_payload.get("promote_outputs", {})
                    )
                    page_budget_manifest_payload["compile_outputs"] = dict(
                        compile_manifest_payload.get("compile_outputs", {})
                    )
                    page_budget_manifest_payload["page_budget_outputs"] = {
                        "page_budget_bundle_path": str(
                            paths["page_budget_bundle_path"]
                        ),
                        "page_budget_record_path": str(
                            paths["page_budget_record_path"]
                        ),
                        "page_budget_status": str(
                            page_budget_payloads.get("page_budget_status", "") or ""
                        ),
                        "blocked_reason": str(
                            page_budget_payloads.get("blocked_reason", "") or ""
                        ),
                        "actual_main_page_count": int(
                            page_budget_payloads.get("actual_main_page_count", 0)
                            or 0
                        ),
                        "main_text_page_target": int(
                            page_budget_payloads.get("main_text_page_target", 0)
                            or 0
                        ),
                        "round_count": int(
                            page_budget_payloads.get("round_count", 0) or 0
                        ),
                        "content_revision_round_count": int(
                            page_budget_payloads.get(
                                "content_revision_round_count",
                                0,
                            )
                            or 0
                        ),
                    }
                    _refresh_page_fit_manifest_sections(
                        manifest_payload=page_budget_manifest_payload,
                        paths=paths,
                    )
                    page_budget_manifest_payload["notes"] = [
                        "Partial-development manifest for paper stage V2.",
                        "Page-budget adjustment first applies layout-only edits; if the exact boundary remains blocked, a bounded whole-paper content revision reruns the canonical writer-to-compile lineage before render capture.",
                    ]
                    _write_json(paths["manifest_path"], page_budget_manifest_payload)
                    current_page_budget_record_path = str(
                        page_budget_payloads.get("page_budget_record_path", "") or ""
                    )
                    current_page_budget_status = str(
                        page_budget_payloads.get("page_budget_status", "") or ""
                    )
                    current_page_budget_blocked_reason = str(
                        page_budget_payloads.get("blocked_reason", "") or ""
                    )
                    page_budget_notes = [
                        "Page-budget adjustment consumed canonical compile outputs and first attempted layout-only paper.tex/paper.pdf repair.",
                    ]
                    if int(
                        page_budget_payloads.get("content_revision_round_count", 0) or 0
                    ) > 0:
                        page_budget_notes.append(
                            "The layout-only repair was insufficient, so a bounded evidence-grounded whole-paper revision reran citation verification, content review, promote, compile, and page-budget validation."
                        )
                    if current_page_budget_status == "completed":
                        page_budget_notes.append(
                            "The six-section main-body page budget satisfied the exact target before render capture."
                        )
                    else:
                        page_budget_notes.append(
                            "The page-budget gate remains blocked; inspect page_budget_record.json before render capture."
                        )
                    subflow_states = update_subflow_state(
                        subflow_states,
                        subflow_id="page_budget_adjustment_loop",
                        status=current_page_budget_status or "blocked",
                        inputs_ready=True,
                        outputs_present=True,
                        implemented=True,
                        notes=page_budget_notes,
                        output_files=page_budget_payloads["output_files"],
                        started_at=page_budget_started_at,
                        finished_at=utc_now_iso(),
                    )
                    materialized_output_files_by_subflow["page_budget_adjustment_loop"] = (
                        page_budget_payloads["output_files"]
                    )
                    page_budget_io_contract = _build_io_contract_with_governance(
                        paths,
                        implemented_subflow_ids=set(
                            _business_subflow_ids_through(
                                "page_budget_adjustment_loop"
                            )
                        ),
                        materialized_output_files=_materialized_output_files_through(
                            last_subflow_id="page_budget_adjustment_loop",
                            output_files_by_subflow=materialized_output_files_by_subflow,
                        ),
                    )
                    _write_json(paths["io_contract_path"], page_budget_io_contract)

                    light_content_review_manifest_payload = page_budget_manifest_payload
                    if current_page_budget_status != "completed":
                        final_gate_reason = (
                            current_page_budget_blocked_reason
                            or PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY
                        )
                    else:
                        light_content_review_started_at = utc_now_iso()
                        try:
                            materialize_light_content_review_bundle(paths=paths)
                            light_content_review_payloads = run_light_content_review(
                                paths=paths
                            )
                            if not light_content_review_payloads.get(
                                "completion_contract_satisfied", False
                            ):
                                raise RuntimeError(
                                    "light_content_review completion contract unsatisfied"
                                )
                            light_content_review_manifest_payload = _manifest_payload(
                                paths=paths,
                                request_payload=request_payload,
                            )
                            light_content_review_manifest_payload["implemented"] = False
                            light_content_review_manifest_payload["status"] = (
                                "partial_development"
                            )
                            light_content_review_manifest_payload["paper_path"] = str(
                                paths["paper_path"]
                            )
                            light_content_review_manifest_payload["paper_source_mode"] = "v2_compiled"
                            light_content_review_manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                                "light_content_review"
                            )
                            light_content_review_manifest_payload["writeup_outputs"] = dict(
                                page_budget_manifest_payload.get("writeup_outputs", {})
                            )
                            light_content_review_manifest_payload["draft_outputs"] = dict(
                                page_budget_manifest_payload.get("draft_outputs", {})
                            )
                            light_content_review_manifest_payload["content_review_outputs"] = dict(
                                page_budget_manifest_payload.get(
                                    "content_review_outputs", {}
                                )
                            )
                            light_content_review_manifest_payload["promote_outputs"] = dict(
                                page_budget_manifest_payload.get(
                                    "promote_outputs", {}
                                )
                            )
                            light_content_review_manifest_payload["compile_outputs"] = dict(
                                page_budget_manifest_payload.get(
                                    "compile_outputs", {}
                                )
                            )
                            light_content_review_manifest_payload["page_budget_outputs"] = dict(
                                page_budget_manifest_payload.get(
                                    "page_budget_outputs", {}
                                )
                            )
                            light_content_review_manifest_payload[
                                "light_content_review_outputs"
                            ] = {
                                "light_content_review_bundle_path": str(
                                    paths["light_content_review_bundle_path"]
                                ),
                                "light_content_review_verdict_path": str(
                                    paths["light_content_review_verdict_path"]
                                ),
                                "light_content_review_issue_packet_path": str(
                                    paths["light_content_review_issue_packet_path"]
                                ),
                                "review_verdict": str(
                                    light_content_review_payloads.get(
                                        "review_verdict", ""
                                    )
                                    or ""
                                ),
                                "light_content_review_status": str(
                                    light_content_review_payloads.get(
                                        "light_content_review_status", ""
                                    )
                                    or ""
                                ),
                                "blocked_reason": str(
                                    light_content_review_payloads.get(
                                        "blocked_reason", ""
                                    )
                                    or ""
                                ),
                                "issue_count": int(
                                    light_content_review_payloads.get("issue_count", 0)
                                    or 0
                                ),
                                "blocking_issue_count": int(
                                    light_content_review_payloads.get(
                                        "blocking_issue_count", 0
                                    )
                                    or 0
                                ),
                            }
                            light_content_review_manifest_payload["notes"] = [
                                "Partial-development manifest for paper stage V2.",
                                "Step 16 light review consumed the active post-page-budget compile artifacts and checked only narrow drift risks before render capture.",
                            ]
                            _write_json(
                                paths["manifest_path"],
                                light_content_review_manifest_payload,
                            )
                            current_light_content_review_status = str(
                                light_content_review_payloads.get(
                                    "light_content_review_status", ""
                                )
                                or ""
                            )
                            current_light_content_review_blocked_reason = str(
                                light_content_review_payloads.get(
                                    "blocked_reason", ""
                                )
                                or ""
                            )
                            light_content_review_notes = [
                                "Light content review consumed page_budget outputs, compile lineage, reviewed grounding lineage, figure cards, and the active canonical paper.pdf/paper.tex surfaces.",
                            ]
                            if (
                                current_light_content_review_status == "completed"
                            ):
                                light_content_review_notes.append(
                                    "Step 16 passed without reopening full content review semantics."
                                )
                            else:
                                light_content_review_notes.append(
                                    "Step 16 blocked before render capture; inspect light_content_review_issue_packet.json."
                                )
                            subflow_states = update_subflow_state(
                                subflow_states,
                                subflow_id="light_content_review",
                                status=current_light_content_review_status or "blocked",
                                inputs_ready=True,
                                outputs_present=True,
                                implemented=True,
                                notes=light_content_review_notes,
                                output_files=light_content_review_payloads["output_files"],
                                started_at=light_content_review_started_at,
                                finished_at=utc_now_iso(),
                            )
                            materialized_output_files_by_subflow["light_content_review"] = (
                                light_content_review_payloads["output_files"]
                            )
                            light_content_review_io_contract = _build_io_contract_with_governance(
                                paths,
                                implemented_subflow_ids=set(
                                    _business_subflow_ids_through(
                                        "light_content_review"
                                    )
                                ),
                                materialized_output_files=_materialized_output_files_through(
                                    last_subflow_id="light_content_review",
                                    output_files_by_subflow=materialized_output_files_by_subflow,
                                ),
                            )
                            _write_json(
                                paths["io_contract_path"],
                                light_content_review_io_contract,
                            )
                            if current_light_content_review_status != "completed":
                                final_gate_reason = (
                                    current_light_content_review_blocked_reason
                                    or PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY
                                )
                        except Exception as exc:
                            error_text = str(exc).strip()
                            subflow_states = update_subflow_state(
                                subflow_states,
                                subflow_id="light_content_review",
                                status="failed",
                                inputs_ready=_light_content_review_failure_inputs_ready(
                                    error_text
                                ),
                                outputs_present=False,
                                implemented=True,
                                notes=[
                                    "light_content_review failed before completion: "
                                    + error_text,
                                ],
                                output_files=[],
                                started_at=light_content_review_started_at,
                                finished_at=utc_now_iso(),
                            )
                            failed_light_content_review_io_contract = _build_io_contract_with_governance(
                                paths,
                                implemented_subflow_ids=set(
                                    _business_subflow_ids_through(
                                        "light_content_review"
                                    )
                                ),
                                materialized_output_files=_materialized_output_files_through(
                                    last_subflow_id="page_budget_adjustment_loop",
                                    output_files_by_subflow=materialized_output_files_by_subflow,
                                ),
                            )
                            _write_json(
                                paths["io_contract_path"],
                                failed_light_content_review_io_contract,
                            )
                            raise _LightContentReviewStageError(error_text) from exc
                except Exception as exc:
                    if isinstance(exc, _LightContentReviewStageError):
                        raise
                    error_text = str(exc).strip()
                    subflow_states = update_subflow_state(
                        subflow_states,
                        subflow_id="page_budget_adjustment_loop",
                        status="failed",
                        inputs_ready=_page_budget_failure_inputs_ready(error_text),
                        outputs_present=False,
                        implemented=True,
                        notes=[
                            "page_budget_adjustment_loop failed before completion: "
                            + error_text,
                        ],
                        output_files=[],
                        started_at=page_budget_started_at,
                        finished_at=utc_now_iso(),
                    )
                    failed_page_budget_io_contract = _build_io_contract_with_governance(
                        paths,
                        implemented_subflow_ids=set(
                            _business_subflow_ids_through(
                                "page_budget_adjustment_loop"
                            )
                        ),
                        materialized_output_files=_materialized_output_files_through(
                            last_subflow_id="writeup_compile",
                            output_files_by_subflow=materialized_output_files_by_subflow,
                        ),
                    )
                    _write_json(
                        paths["io_contract_path"], failed_page_budget_io_contract
                    )
                    raise _PageBudgetStageError(error_text) from exc

                if current_light_content_review_status == "completed":
                    render_capture_started_at = utc_now_iso()
                    try:
                        materialize_render_capture_bundle(paths=paths)
                        render_capture_payloads = run_render_capture(paths=paths)
                        if not render_capture_payloads.get(
                            "completion_contract_satisfied", False
                        ):
                            raise RuntimeError(
                                "render_capture completion contract unsatisfied"
                            )
                        render_manifest_payload = _manifest_payload(
                            paths=paths,
                            request_payload=request_payload,
                        )
                        render_manifest_payload["implemented"] = False
                        render_manifest_payload["status"] = "partial_development"
                        render_manifest_payload["paper_path"] = str(paths["paper_path"])
                        render_manifest_payload["paper_source_mode"] = "v2_compiled"
                        render_manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                            "render_capture"
                        )
                        render_manifest_payload["writeup_outputs"] = dict(
                            light_content_review_manifest_payload.get(
                                "writeup_outputs", {}
                            )
                        )
                        render_manifest_payload["draft_outputs"] = dict(
                            light_content_review_manifest_payload.get(
                                "draft_outputs", {}
                            )
                        )
                        render_manifest_payload["content_review_outputs"] = dict(
                            light_content_review_manifest_payload.get(
                                "content_review_outputs", {}
                            )
                        )
                        render_manifest_payload["promote_outputs"] = dict(
                            light_content_review_manifest_payload.get(
                                "promote_outputs", {}
                            )
                        )
                        render_manifest_payload["compile_outputs"] = dict(
                            light_content_review_manifest_payload.get(
                                "compile_outputs", {}
                            )
                        )
                        render_manifest_payload["page_budget_outputs"] = dict(
                            light_content_review_manifest_payload.get(
                                "page_budget_outputs", {}
                            )
                        )
                        render_manifest_payload["light_content_review_outputs"] = dict(
                            light_content_review_manifest_payload.get(
                                "light_content_review_outputs", {}
                            )
                        )
                        render_manifest_payload["render_outputs"] = {
                            "render_capture_bundle_path": str(
                                paths["render_capture_bundle_path"]
                            ),
                            "render_manifest_path": str(paths["render_manifest_path"]),
                            "page_index_path": str(paths["page_index_path"]),
                            "page_images_dir": str(paths["render_page_images_dir"]),
                            "render_capture_status": "completed",
                            "capture_quality": str(
                                render_capture_payloads.get("capture_quality", "") or ""
                            ),
                            "warnings": list(
                                render_capture_payloads.get("warnings", [])
                            ),
                        }
                        render_manifest_payload["notes"] = [
                            "Partial-development manifest for paper stage V2.",
                            "Render capture consumed page-budget outputs plus the light-content-review pass verdict before emitting page capture artifacts.",
                        ]
                        _write_json(paths["manifest_path"], render_manifest_payload)
                        render_capture_notes = [
                            "Render capture consumed page_budget outputs, the light-content-review pass verdict, and paper.pdf.",
                        ]
                        if (
                            str(render_capture_payloads.get("capture_quality", "") or "")
                            == "degraded"
                        ):
                            render_capture_notes.append(
                                "Render capture completed in degraded mode; inspect render_manifest.json warnings for missing page images or renderer limitations."
                            )
                        else:
                            render_capture_notes.append(
                                "Render capture completed with page images and page_index.json aligned to the canonical paper.pdf."
                            )
                        subflow_states = update_subflow_state(
                            subflow_states,
                            subflow_id="render_capture",
                            status="completed",
                            inputs_ready=True,
                            outputs_present=True,
                            implemented=True,
                            notes=render_capture_notes,
                            output_files=render_capture_payloads["output_files"],
                            started_at=render_capture_started_at,
                            finished_at=utc_now_iso(),
                        )
                        current_render_capture_status = "completed"
                        materialized_output_files_by_subflow["render_capture"] = (
                            render_capture_payloads["output_files"]
                        )
                        render_io_contract = _build_io_contract_with_governance(
                            paths,
                            implemented_subflow_ids=set(
                                _business_subflow_ids_through("render_capture")
                            ),
                            materialized_output_files=_materialized_output_files_through(
                                last_subflow_id="render_capture",
                                output_files_by_subflow=materialized_output_files_by_subflow,
                            ),
                        )
                        _write_json(paths["io_contract_path"], render_io_contract)
                    except Exception as exc:
                        error_text = str(exc).strip()
                        subflow_states = update_subflow_state(
                            subflow_states,
                            subflow_id="render_capture",
                            status="failed",
                            inputs_ready=_render_capture_failure_inputs_ready(
                                error_text
                            ),
                            outputs_present=False,
                            implemented=True,
                            notes=[
                                "render_capture failed before completion: "
                                + error_text,
                            ],
                            output_files=[],
                            started_at=render_capture_started_at,
                            finished_at=utc_now_iso(),
                        )
                        current_render_capture_status = "failed"
                        failed_render_io_contract = _build_io_contract_with_governance(
                            paths,
                            implemented_subflow_ids=set(
                                _business_subflow_ids_through("render_capture")
                            ),
                            materialized_output_files=_materialized_output_files_through(
                                last_subflow_id="light_content_review",
                                output_files_by_subflow=materialized_output_files_by_subflow,
                            ),
                        )
                        _write_json(paths["io_contract_path"], failed_render_io_contract)
                        raise _RenderCaptureStageError(error_text) from exc

                if current_render_capture_status == "completed":
                    pdf_review_started_at = utc_now_iso()
                    try:
                        materialize_pdf_review_bundle(paths=paths)
                        pdf_review_payloads = run_pdf_review(paths=paths)
                        if not pdf_review_payloads.get(
                            "completion_contract_satisfied", False
                        ):
                            raise RuntimeError(
                                "pdf_review completion contract unsatisfied"
                            )
                        pdf_review_manifest_payload = _manifest_payload(
                            paths=paths,
                            request_payload=request_payload,
                        )
                        pdf_review_manifest_payload["implemented"] = False
                        pdf_review_manifest_payload["status"] = "partial_development"
                        pdf_review_manifest_payload["paper_path"] = str(
                            paths["paper_path"]
                        )
                        pdf_review_manifest_payload["paper_source_mode"] = "v2_compiled"
                        pdf_review_manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                            "pdf_review"
                        )
                        pdf_review_manifest_payload["writeup_outputs"] = dict(
                            render_manifest_payload.get("writeup_outputs", {})
                        )
                        pdf_review_manifest_payload["draft_outputs"] = dict(
                            render_manifest_payload.get("draft_outputs", {})
                        )
                        pdf_review_manifest_payload["content_review_outputs"] = dict(
                            render_manifest_payload.get("content_review_outputs", {})
                        )
                        pdf_review_manifest_payload["promote_outputs"] = dict(
                            render_manifest_payload.get("promote_outputs", {})
                        )
                        pdf_review_manifest_payload["compile_outputs"] = dict(
                            render_manifest_payload.get("compile_outputs", {})
                        )
                        pdf_review_manifest_payload["page_budget_outputs"] = dict(
                            render_manifest_payload.get("page_budget_outputs", {})
                        )
                        pdf_review_manifest_payload["light_content_review_outputs"] = dict(
                            render_manifest_payload.get(
                                "light_content_review_outputs", {}
                            )
                        )
                        pdf_review_manifest_payload["render_outputs"] = dict(
                            render_manifest_payload.get("render_outputs", {})
                        )
                        pdf_review_manifest_payload["pdf_review_outputs"] = {
                            "pdf_review_bundle_path": str(
                                paths["pdf_review_bundle_path"]
                            ),
                            "pdf_review_verdict_path": str(
                                paths["pdf_review_verdict_path"]
                            ),
                            "pdf_review_issue_packet_path": str(
                                paths["pdf_review_issue_packet_path"]
                            ),
                            "pdf_review_status": "completed",
                            "review_verdict": str(
                                pdf_review_payloads.get("review_verdict", "") or ""
                            ),
                            "issue_count": int(
                                pdf_review_payloads.get("issue_count", 0) or 0
                            ),
                            "blocking_issue_count": int(
                                pdf_review_payloads.get("blocking_issue_count", 0)
                                or 0
                            ),
                        }
                        pdf_review_manifest_payload["notes"] = [
                            "Partial-development manifest for paper stage V2.",
                            "PDF review consumed render-native canonical artifacts plus the directly frozen page-budget record without reviving old route-review sidecars.",
                        ]
                        _write_json(
                            paths["manifest_path"], pdf_review_manifest_payload
                        )
                        pdf_review_notes = [
                            "PDF review consumed render_capture_bundle.json, render_manifest.json, page_index.json, compile_record.json, page_budget_record.json, and paper.pdf.",
                        ]
                        if (
                            str(pdf_review_payloads.get("review_verdict", "") or "")
                            == "pass"
                        ):
                            pdf_review_notes.append(
                                "PDF review completed without blocking issues on the canonical render-owned artifacts."
                            )
                        else:
                            pdf_review_notes.append(
                                "PDF review completed with blocking issues; inspect pdf_review_verdict.json and pdf_review_issue_packet.json."
                            )
                        subflow_states = update_subflow_state(
                            subflow_states,
                            subflow_id="pdf_review",
                            status="completed",
                            inputs_ready=True,
                            outputs_present=True,
                            implemented=True,
                            notes=pdf_review_notes,
                            output_files=pdf_review_payloads["output_files"],
                            started_at=pdf_review_started_at,
                            finished_at=utc_now_iso(),
                        )
                        current_pdf_review_status = "completed"
                        materialized_output_files_by_subflow["pdf_review"] = (
                            pdf_review_payloads["output_files"]
                        )
                        pdf_review_io_contract = _build_io_contract_with_governance(
                            paths,
                            implemented_subflow_ids=set(
                                _business_subflow_ids_through("pdf_review")
                            ),
                            materialized_output_files=_materialized_output_files_through(
                                last_subflow_id="pdf_review",
                                output_files_by_subflow=materialized_output_files_by_subflow,
                            ),
                        )
                        _write_json(paths["io_contract_path"], pdf_review_io_contract)

                        review_blocked_patch_started_at = utc_now_iso()
                        review_blocked_patch_committed = False
                        try:
                            review_blocked_patch_payloads = (
                                materialize_and_run_review_blocked_patch_loop(paths=paths)
                            )
                            review_blocked_patch_committed = True
                            review_blocked_patch_notes = [
                                "Review-blocked patch planning consumed only pdf_review_bundle.json, pdf_review_verdict.json, pdf_review_issue_packet.json, compile_record.json, page_budget_record.json, paper_stage_policy.json, and canonical paper.md.",
                            ]
                            if review_blocked_patch_payloads.get(
                                "patch_required", False
                            ):
                                review_blocked_patch_notes.append(
                                    "Blocking PDF review issues were packaged into a read-only V2 patch contract for later revision."
                                )
                            else:
                                review_blocked_patch_notes.append(
                                    "No blocking PDF review issues remained, so only the lineage-safe patch record was written."
                                )
                            (
                                subflow_states,
                                materialized_output_files_by_subflow,
                                current_review_blocked_patch_record_path,
                                current_review_blocked_patch_contract_path,
                            ) = _apply_committed_review_blocked_patch_payload(
                                subflow_states=subflow_states,
                                materialized_output_files_by_subflow=(
                                    materialized_output_files_by_subflow
                                ),
                                payload=review_blocked_patch_payloads,
                                started_at=review_blocked_patch_started_at,
                                notes=review_blocked_patch_notes,
                            )
                            (
                                subflow_states,
                                materialized_output_files_by_subflow,
                            ) = _apply_page_fit_revalidated_subflows(
                                subflow_states=subflow_states,
                                materialized_output_files_by_subflow=(
                                    materialized_output_files_by_subflow
                                ),
                                revalidated_subflows=review_blocked_patch_payloads.get(
                                    "revalidated_subflows",
                                    {},
                                ),
                            )
                            review_blocked_manifest_payload = _manifest_payload(
                                paths=paths,
                                request_payload=request_payload,
                            )
                            review_blocked_manifest_payload["implemented"] = False
                            review_blocked_manifest_payload["status"] = (
                                "partial_development"
                            )
                            review_blocked_manifest_payload["paper_path"] = str(
                                paths["paper_path"]
                            )
                            review_blocked_manifest_payload["paper_source_mode"] = (
                                "v2_compiled"
                            )
                            review_blocked_manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                                "review_blocked_patch_loop"
                            )
                            review_blocked_manifest_payload["writeup_outputs"] = dict(
                                pdf_review_manifest_payload.get(
                                    "writeup_outputs", {}
                                )
                            )
                            review_blocked_manifest_payload["draft_outputs"] = dict(
                                pdf_review_manifest_payload.get("draft_outputs", {})
                            )
                            review_blocked_manifest_payload[
                                "content_review_outputs"
                            ] = dict(
                                pdf_review_manifest_payload.get(
                                    "content_review_outputs", {}
                                )
                            )
                            review_blocked_manifest_payload["promote_outputs"] = dict(
                                pdf_review_manifest_payload.get(
                                    "promote_outputs", {}
                                )
                            )
                            review_blocked_manifest_payload["compile_outputs"] = dict(
                                pdf_review_manifest_payload.get(
                                    "compile_outputs", {}
                                )
                            )
                            review_blocked_manifest_payload["page_budget_outputs"] = dict(
                                pdf_review_manifest_payload.get(
                                    "page_budget_outputs", {}
                                )
                            )
                            review_blocked_manifest_payload[
                                "light_content_review_outputs"
                            ] = dict(
                                pdf_review_manifest_payload.get(
                                    "light_content_review_outputs", {}
                                )
                            )
                            review_blocked_manifest_payload["render_outputs"] = dict(
                                pdf_review_manifest_payload.get("render_outputs", {})
                            )
                            review_blocked_manifest_payload["pdf_review_outputs"] = dict(
                                pdf_review_manifest_payload.get(
                                    "pdf_review_outputs", {}
                                )
                            )
                            review_blocked_manifest_payload[
                                "review_blocked_patch_outputs"
                            ] = {
                                "review_blocked_patch_bundle_path": str(
                                    paths["review_blocked_patch_bundle_path"]
                                ),
                                "review_blocked_patch_record_path": str(
                                    paths["review_blocked_patch_record_path"]
                                ),
                                "review_blocked_patch_contract_path": str(
                                    review_blocked_patch_payloads.get(
                                        "review_blocked_patch_contract_path", ""
                                    )
                                    or ""
                                ),
                                "review_verdict": str(
                                    review_blocked_patch_payloads.get(
                                        "review_verdict", ""
                                    )
                                    or ""
                                ),
                                "patch_required": bool(
                                    review_blocked_patch_payloads.get(
                                        "patch_required", False
                                    )
                                ),
                                "issue_count": int(
                                    review_blocked_patch_payloads.get(
                                        "issue_count", 0
                                    )
                                    or 0
                                ),
                                "blocking_issue_count": int(
                                    review_blocked_patch_payloads.get(
                                        "blocking_issue_count", 0
                                    )
                                    or 0
                                ),
                                "patch_loop_status": str(
                                    review_blocked_patch_payloads.get(
                                        "patch_loop_status", ""
                                    )
                                    or ""
                                ),
                                "rounds_attempted": int(
                                    review_blocked_patch_payloads.get(
                                        "rounds_attempted", 0
                                    )
                                    or 0
                                ),
                                "max_rounds": int(
                                    review_blocked_patch_payloads.get(
                                        "max_rounds", 0
                                    )
                                    or 0
                                ),
                                "planned_patch_ids": list(
                                    review_blocked_patch_payloads.get(
                                        "planned_patch_ids", []
                                    )
                                    or []
                                ),
                                "remaining_issue_ids": list(
                                    review_blocked_patch_payloads.get(
                                        "remaining_issue_ids", []
                                    )
                                    or []
                                ),
                            }
                            _refresh_page_fit_manifest_sections(
                                manifest_payload=review_blocked_manifest_payload,
                                paths=paths,
                            )
                            review_blocked_manifest_payload["notes"] = [
                                "Partial-development manifest for paper stage V2.",
                                "Review-blocked patch planning consumed only pdf_review_bundle.json, PDF review outputs, compile_record.json, page_budget_record.json, paper_stage_policy.json, and canonical paper.md without reviving old patch-round, route-audit, or sidecar artifacts.",
                            ]
                            _write_json(
                                paths["manifest_path"],
                                review_blocked_manifest_payload,
                            )
                            review_blocked_patch_io_contract = _build_io_contract_with_governance(
                                paths,
                                implemented_subflow_ids=set(
                                    _business_subflow_ids_through(
                                        "review_blocked_patch_loop"
                                    )
                                ),
                                materialized_output_files=_materialized_output_files_through(
                                    last_subflow_id="review_blocked_patch_loop",
                                    output_files_by_subflow=materialized_output_files_by_subflow,
                                ),
                            )
                            _write_json(
                                paths["io_contract_path"],
                                review_blocked_patch_io_contract,
                            )
                        except Exception as exc:
                            error_text = str(exc).strip()
                            if review_blocked_patch_committed:
                                committed_failure_notes = [
                                    *review_blocked_patch_notes,
                                    "Step 19 committed before runner finalization failed; route audit and publish were not started: "
                                    + error_text,
                                ]
                                (
                                    subflow_states,
                                    materialized_output_files_by_subflow,
                                    current_review_blocked_patch_record_path,
                                    current_review_blocked_patch_contract_path,
                                ) = _apply_committed_review_blocked_patch_payload(
                                    subflow_states=subflow_states,
                                    materialized_output_files_by_subflow=(
                                        materialized_output_files_by_subflow
                                    ),
                                    payload=review_blocked_patch_payloads,
                                    started_at=review_blocked_patch_started_at,
                                    notes=committed_failure_notes,
                                )
                                last_materialized_subflow_id = (
                                    "review_blocked_patch_loop"
                                )
                            else:
                                current_review_blocked_patch_record_path = ""
                                current_review_blocked_patch_contract_path = ""
                                subflow_states = update_subflow_state(
                                    subflow_states,
                                    subflow_id="review_blocked_patch_loop",
                                    status="failed",
                                    inputs_ready=_review_blocked_patch_failure_inputs_ready(
                                        error_text
                                    ),
                                    outputs_present=False,
                                    implemented=True,
                                    notes=[
                                        "review_blocked_patch_loop failed before completion: "
                                        + error_text,
                                    ],
                                    output_files=[],
                                    started_at=review_blocked_patch_started_at,
                                    finished_at=utc_now_iso(),
                                )
                                last_materialized_subflow_id = "pdf_review"
                            failed_review_blocked_patch_io_contract = _build_io_contract_with_governance(
                                paths,
                                implemented_subflow_ids=set(
                                    _business_subflow_ids_through(
                                        "review_blocked_patch_loop"
                                    )
                                ),
                                materialized_output_files=_materialized_output_files_through(
                                    last_subflow_id=last_materialized_subflow_id,
                                    output_files_by_subflow=materialized_output_files_by_subflow,
                                ),
                            )
                            try:
                                _write_json(
                                    paths["io_contract_path"],
                                    failed_review_blocked_patch_io_contract,
                                )
                            except Exception as persist_exc:
                                error_text = (
                                    error_text
                                    + " | review_blocked_patch_failed_io_contract_persist_failed: "
                                    + str(persist_exc).strip()
                                )
                                if review_blocked_patch_committed:
                                    (
                                        subflow_states,
                                        materialized_output_files_by_subflow,
                                        current_review_blocked_patch_record_path,
                                        current_review_blocked_patch_contract_path,
                                    ) = _apply_committed_review_blocked_patch_payload(
                                        subflow_states=subflow_states,
                                        materialized_output_files_by_subflow=(
                                            materialized_output_files_by_subflow
                                        ),
                                        payload=review_blocked_patch_payloads,
                                        started_at=review_blocked_patch_started_at,
                                        notes=[
                                            *review_blocked_patch_notes,
                                            "Step 19 committed, but runner finalization and fallback IO-contract persistence failed: "
                                            + error_text,
                                        ],
                                    )
                                else:
                                    subflow_states = update_subflow_state(
                                        subflow_states,
                                        subflow_id="review_blocked_patch_loop",
                                        status="failed",
                                        inputs_ready=_review_blocked_patch_failure_inputs_ready(
                                            error_text
                                        ),
                                        outputs_present=False,
                                        implemented=True,
                                        notes=[
                                            "review_blocked_patch_loop failed before completion: "
                                            + error_text,
                                        ],
                                        output_files=[],
                                        started_at=review_blocked_patch_started_at,
                                        finished_at=utc_now_iso(),
                                    )
                            raise _ReviewBlockedPatchStageError(error_text) from exc

                        route_audit_started_at = utc_now_iso()
                        try:
                            materialize_route_audit_bundle(paths=paths)
                            route_audit_payloads = run_route_audit(paths=paths)
                            if not route_audit_payloads.get(
                                "completion_contract_satisfied", False
                            ):
                                raise RuntimeError(
                                    "route_audit completion contract unsatisfied"
                                )
                            route_audit_manifest_payload = _manifest_payload(
                                paths=paths,
                                request_payload=request_payload,
                            )
                            route_audit_manifest_payload["implemented"] = False
                            route_audit_manifest_payload["status"] = (
                                "partial_development"
                            )
                            route_audit_manifest_payload["paper_path"] = str(
                                paths["paper_path"]
                            )
                            route_audit_manifest_payload["paper_source_mode"] = (
                                "v2_compiled"
                            )
                            route_audit_manifest_payload["implemented_subflows"] = _business_subflow_ids_through(
                                "route_audit"
                            )
                            route_audit_manifest_payload["writeup_outputs"] = dict(
                                review_blocked_manifest_payload.get("writeup_outputs", {})
                            )
                            route_audit_manifest_payload["draft_outputs"] = dict(
                                review_blocked_manifest_payload.get("draft_outputs", {})
                            )
                            route_audit_manifest_payload["content_review_outputs"] = dict(
                                review_blocked_manifest_payload.get(
                                    "content_review_outputs", {}
                                )
                            )
                            route_audit_manifest_payload["promote_outputs"] = dict(
                                review_blocked_manifest_payload.get(
                                    "promote_outputs", {}
                                )
                            )
                            route_audit_manifest_payload["compile_outputs"] = dict(
                                review_blocked_manifest_payload.get(
                                    "compile_outputs", {}
                                )
                            )
                            route_audit_manifest_payload["page_budget_outputs"] = dict(
                                review_blocked_manifest_payload.get(
                                    "page_budget_outputs", {}
                                )
                            )
                            route_audit_manifest_payload["light_content_review_outputs"] = dict(
                                review_blocked_manifest_payload.get(
                                    "light_content_review_outputs", {}
                                )
                            )
                            route_audit_manifest_payload["render_outputs"] = dict(
                                review_blocked_manifest_payload.get("render_outputs", {})
                            )
                            route_audit_manifest_payload["pdf_review_outputs"] = dict(
                                review_blocked_manifest_payload.get(
                                    "pdf_review_outputs", {}
                                )
                            )
                            route_audit_manifest_payload[
                                "review_blocked_patch_outputs"
                            ] = dict(
                                review_blocked_manifest_payload.get(
                                    "review_blocked_patch_outputs", {}
                                )
                            )
                            route_audit_manifest_payload["route_audit_outputs"] = {
                                "route_audit_bundle_path": str(
                                    paths["route_audit_bundle_path"]
                                ),
                                "route_audit_path": str(
                                    route_audit_payloads.get("route_audit_path", "") or ""
                                ),
                                "route_audit_status": str(
                                    route_audit_payloads.get(
                                        "route_audit_status", ""
                                    )
                                    or ""
                                ),
                                "publish_bundle_path": str(
                                    route_audit_payloads.get(
                                        "publish_bundle_path", ""
                                    )
                                    or ""
                                ),
                                "review_verdict": str(
                                    route_audit_payloads.get("review_verdict", "") or ""
                                ),
                                "patch_required": bool(
                                    route_audit_payloads.get("patch_required", False)
                                ),
                                "issue_count": int(
                                    route_audit_payloads.get("issue_count", 0) or 0
                                ),
                                "blocking_issue_count": int(
                                    route_audit_payloads.get(
                                        "blocking_issue_count", 0
                                    )
                                    or 0
                                ),
                            }
                            route_audit_manifest_payload["notes"] = [
                                "Partial-development manifest for paper stage V2.",
                                "Route audit materialized a standalone pre-publish audit artifact and downstream publish bundle from the frozen review-blocked lineage before publish_gate.",
                            ]
                            _write_json(
                                paths["manifest_path"],
                                route_audit_manifest_payload,
                            )
                            route_audit_notes = [
                                "Route audit consumed the frozen review-blocked patch lineage and page-budget evidence without making the publish decision.",
                                "It materialized route_audit.json and publish_bundle.json as explicit pre-publish seam artifacts.",
                            ]
                            subflow_states = update_subflow_state(
                                subflow_states,
                                subflow_id="route_audit",
                                status="completed",
                                inputs_ready=True,
                                outputs_present=True,
                                implemented=True,
                                notes=route_audit_notes,
                                output_files=route_audit_payloads["output_files"],
                                started_at=route_audit_started_at,
                                finished_at=utc_now_iso(),
                            )
                            materialized_output_files_by_subflow["route_audit"] = (
                                route_audit_payloads["output_files"]
                            )
                            current_route_audit_path = str(
                                route_audit_payloads.get("route_audit_path", "") or ""
                            )
                            current_publish_bundle_path = str(
                                route_audit_payloads.get("publish_bundle_path", "")
                                or ""
                            )
                            current_route_audit_status = str(
                                route_audit_payloads.get("route_audit_status", "")
                                or "completed"
                            )
                            route_audit_io_contract = _build_io_contract_with_governance(
                                paths,
                                implemented_subflow_ids=set(
                                    _business_subflow_ids_through("route_audit")
                                ),
                                materialized_output_files=_materialized_output_files_through(
                                    last_subflow_id="route_audit",
                                    output_files_by_subflow=materialized_output_files_by_subflow,
                                ),
                            )
                            _write_json(
                                paths["io_contract_path"],
                                route_audit_io_contract,
                            )
                        except Exception as exc:
                            error_text = str(exc).strip()
                            error_text += _cleanup_route_audit_after_failure(
                                paths=paths
                            )
                            current_route_audit_path = ""
                            current_publish_bundle_path = ""
                            current_route_audit_status = ""
                            subflow_states = update_subflow_state(
                                subflow_states,
                                subflow_id="route_audit",
                                status="failed",
                                inputs_ready=_route_audit_failure_inputs_ready(
                                    error_text
                                ),
                                outputs_present=False,
                                implemented=True,
                                notes=[
                                    "route_audit failed before completion: "
                                    + error_text,
                                ],
                                output_files=[],
                                started_at=route_audit_started_at,
                                finished_at=utc_now_iso(),
                            )
                            failed_route_audit_io_contract = _build_io_contract_with_governance(
                                paths,
                                implemented_subflow_ids=set(
                                    _business_subflow_ids_through("route_audit")
                                ),
                                materialized_output_files=_materialized_output_files_through(
                                    last_subflow_id="review_blocked_patch_loop",
                                    output_files_by_subflow=materialized_output_files_by_subflow,
                                ),
                            )
                            try:
                                _write_json(
                                    paths["io_contract_path"],
                                    failed_route_audit_io_contract,
                                )
                            except Exception as persist_exc:
                                error_text = (
                                    error_text
                                    + " | route_audit_failed_io_contract_persist_failed: "
                                    + str(persist_exc).strip()
                                )
                                subflow_states = update_subflow_state(
                                    subflow_states,
                                    subflow_id="route_audit",
                                    status="failed",
                                    inputs_ready=_route_audit_failure_inputs_ready(
                                        error_text
                                    ),
                                    outputs_present=False,
                                    implemented=True,
                                    notes=[
                                        "route_audit failed before completion: "
                                        + error_text,
                                    ],
                                    output_files=[],
                                    started_at=route_audit_started_at,
                                    finished_at=utc_now_iso(),
                                )
                            raise _RouteAuditStageError(error_text) from exc

                        publish_gate_started_at = utc_now_iso()
                        try:
                            publish_gate_payloads = run_publish_gate(paths=paths)
                            if not publish_gate_payloads.get(
                                "completion_contract_satisfied", False
                            ):
                                raise RuntimeError(
                                    "gate_results_publish_status completion contract unsatisfied"
                                )
                            gate_output_files = list(
                                publish_gate_payloads.get("output_files", [])
                            )
                            gate_output_files.extend(
                                [str(paths["status_path"]), str(paths["audit_path"])]
                            )
                            gate_notes = [
                                "Final publish gate consumed the frozen route-audit-owned publish bundle and revalidated only canonical V2 lineage artifacts.",
                            ]
                            if publish_gate_payloads.get("published", False):
                                gate_notes.append(
                                    "The final V2 gate authorized the canonical paper.md and paper.pdf for release."
                                )
                            elif (
                                str(publish_gate_payloads.get("gate_decision", "") or "")
                                == "upstream_rework_required"
                            ):
                                gate_notes.append(
                                    "The final V2 gate escalated to upstream rework because the route-audit scientific/content objective summary is not publish-ready."
                                )
                            else:
                                gate_notes.append(
                                    "The final V2 gate withheld publication because blocking PDF review issues remain active."
                                )
                            subflow_states = update_subflow_state(
                                subflow_states,
                                subflow_id="gate_results_publish_status",
                                status="completed",
                                inputs_ready=True,
                                outputs_present=True,
                                implemented=True,
                                notes=gate_notes,
                                output_files=gate_output_files,
                                started_at=publish_gate_started_at,
                                finished_at=utc_now_iso(),
                            )
                            materialized_output_files_by_subflow[
                                "gate_results_publish_status"
                            ] = gate_output_files
                            current_publish_gate_path = str(
                                publish_gate_payloads.get("publish_gate_path", "")
                                or ""
                            )
                            current_gate_decision = str(
                                publish_gate_payloads.get("gate_decision", "") or ""
                            )
                            current_publish_blocked_reason = (
                                str(publish_gate_payloads.get("reason", "") or "")
                                if current_gate_decision == "publish_blocked"
                                else ""
                            )
                            current_publish_blocking_issue_count = int(
                                publish_gate_payloads.get(
                                    "publish_blocking_issue_count", 0
                                )
                                or 0
                            )
                            final_gate_success = bool(
                                publish_gate_payloads.get("published", False)
                            )
                            final_gate_published = bool(
                                publish_gate_payloads.get("published", False)
                            )
                            final_gate_reason = str(
                                publish_gate_payloads.get("reason", "") or ""
                            ).strip() or PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY
                            publish_gate_io_contract = _build_io_contract_with_governance(
                                paths,
                                implemented_subflow_ids=set(
                                    _business_subflow_ids_through(
                                        "gate_results_publish_status"
                                    )
                                ),
                                materialized_output_files=_materialized_output_files_through(
                                    last_subflow_id="gate_results_publish_status",
                                    output_files_by_subflow=materialized_output_files_by_subflow,
                                ),
                            )
                            _write_json(
                                paths["io_contract_path"], publish_gate_io_contract
                            )
                        except Exception as exc:
                            error_text = str(exc).strip()
                            error_text += _cleanup_publish_gate_after_failure(
                                paths=paths
                            )
                            current_publish_gate_path = ""
                            current_gate_decision = ""
                            current_publish_blocked_reason = ""
                            current_publish_blocking_issue_count = 0
                            final_gate_success = False
                            final_gate_published = False
                            final_gate_reason = PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY
                            subflow_states = update_subflow_state(
                                subflow_states,
                                subflow_id="gate_results_publish_status",
                                status="failed",
                                inputs_ready=_publish_gate_failure_inputs_ready(
                                    error_text
                                ),
                                outputs_present=False,
                                implemented=True,
                                notes=[
                                    "gate_results_publish_status failed before completion: "
                                    + error_text,
                                ],
                                output_files=[],
                                started_at=publish_gate_started_at,
                                finished_at=utc_now_iso(),
                            )
                            try:
                                failed_publish_gate_io_contract = _build_io_contract_with_governance(
                                    paths,
                                    implemented_subflow_ids=set(
                                        _business_subflow_ids_through(
                                            "gate_results_publish_status"
                                        )
                                    ),
                                    materialized_output_files=_materialized_output_files_through(
                                        last_subflow_id="route_audit",
                                        output_files_by_subflow=materialized_output_files_by_subflow,
                                    ),
                                )
                                _write_json(
                                    paths["io_contract_path"],
                                    failed_publish_gate_io_contract,
                                )
                            except Exception as persist_exc:
                                error_text = (
                                    error_text
                                    + " | publish_gate_failed_io_contract_persist_failed: "
                                    + str(persist_exc).strip()
                                )
                                subflow_states = update_subflow_state(
                                    subflow_states,
                                    subflow_id="gate_results_publish_status",
                                    status="failed",
                                    inputs_ready=_publish_gate_failure_inputs_ready(
                                        error_text
                                    ),
                                    outputs_present=False,
                                    implemented=True,
                                    notes=[
                                        "gate_results_publish_status failed before completion: "
                                        + error_text,
                                    ],
                                    output_files=[],
                                    started_at=publish_gate_started_at,
                                    finished_at=utc_now_iso(),
                                )
                            raise _PublishGateStageError(error_text) from exc
                    except Exception as exc:
                        if isinstance(
                            exc,
                            (
                                _ReviewBlockedPatchStageError,
                                _RouteAuditStageError,
                                _PublishGateStageError,
                            ),
                        ):
                            raise
                        error_text = str(exc).strip()
                        error_text += _cleanup_pdf_review_after_failure(paths=paths)
                        subflow_states = update_subflow_state(
                            subflow_states,
                            subflow_id="pdf_review",
                            status="failed",
                            inputs_ready=_pdf_review_failure_inputs_ready(error_text),
                            outputs_present=False,
                            implemented=True,
                            notes=[
                                "pdf_review failed before completion: " + error_text,
                            ],
                            output_files=[],
                            started_at=pdf_review_started_at,
                            finished_at=utc_now_iso(),
                        )
                        current_pdf_review_status = "failed"
                        failed_pdf_review_io_contract = _build_io_contract_with_governance(
                            paths,
                            implemented_subflow_ids=set(
                                _business_subflow_ids_through("pdf_review")
                            ),
                            materialized_output_files=_materialized_output_files_through(
                                last_subflow_id="render_capture",
                                output_files_by_subflow=materialized_output_files_by_subflow,
                            ),
                        )
                        try:
                            _write_json(
                                paths["io_contract_path"], failed_pdf_review_io_contract
                            )
                        except Exception as persist_exc:
                            error_text = (
                                error_text
                                + " | pdf_review_failed_io_contract_persist_failed: "
                                + str(persist_exc).strip()
                            )
                            subflow_states = update_subflow_state(
                                subflow_states,
                                subflow_id="pdf_review",
                                status="failed",
                                inputs_ready=_pdf_review_failure_inputs_ready(error_text),
                                outputs_present=False,
                                implemented=True,
                                notes=[
                                    "pdf_review failed before completion: " + error_text,
                                ],
                                output_files=[],
                                started_at=pdf_review_started_at,
                                finished_at=utc_now_iso(),
                            )
                        raise _PdfReviewStageError(error_text) from exc
            except Exception as exc:
                if isinstance(
                    exc,
                    (
                        _PageBudgetStageError,
                        _LightContentReviewStageError,
                        _RenderCaptureStageError,
                        _PdfReviewStageError,
                        _ReviewBlockedPatchStageError,
                        _RouteAuditStageError,
                        _PublishGateStageError,
                    ),
                ):
                    raise
                error_text = str(exc).strip()
                error_text += _cleanup_compile_after_failure(paths=paths)
                subflow_states = update_subflow_state(
                    subflow_states,
                    subflow_id="writeup_compile",
                    status="failed",
                    inputs_ready=_compile_failure_inputs_ready(error_text),
                    outputs_present=False,
                    implemented=True,
                    notes=[
                        "writeup_compile failed before completion: " + error_text,
                    ],
                    output_files=[],
                    started_at=compile_started_at,
                    finished_at=utc_now_iso(),
                )
                try:
                    failed_compile_io_contract = _build_io_contract_with_governance(
                        paths,
                        implemented_subflow_ids=set(
                            _business_subflow_ids_through("writeup_compile")
                        ),
                        materialized_output_files=_materialized_output_files_through(
                            last_subflow_id="promote",
                            output_files_by_subflow=materialized_output_files_by_subflow,
                        ),
                    )
                    _write_json(paths["io_contract_path"], failed_compile_io_contract)
                except Exception as persist_exc:
                    error_text = (
                        error_text
                        + " | writeup_compile_failed_io_contract_persist_failed: "
                        + str(persist_exc).strip()
                    )
                    subflow_states = update_subflow_state(
                        subflow_states,
                        subflow_id="writeup_compile",
                        status="failed",
                        inputs_ready=_compile_failure_inputs_ready(error_text),
                        outputs_present=False,
                        implemented=True,
                        notes=[
                            "writeup_compile failed before completion: " + error_text,
                        ],
                        output_files=[],
                        started_at=compile_started_at,
                        finished_at=utc_now_iso(),
                    )
                raise RuntimeError(error_text) from exc
    except Exception as exc:
        final_reason = f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: {str(exc).strip()}"
        final_success = False
        final_published = False
    else:
        final_reason = str(final_gate_reason or PAPER_STAGE_V2_REASON_SCAFFOLD_ONLY)
        final_success = bool(final_gate_success)
        final_published = bool(final_gate_published)

    status_payload = build_status_payload(
        paths=paths,
        subflow_states=subflow_states,
        success=final_success,
        reason=final_reason,
        published=final_published,
        promote_status=locals().get("current_promote_status", ""),
        promote_blocked_reason=locals().get("current_promote_blocked_reason", ""),
        page_budget_status=locals().get("current_page_budget_status", ""),
        page_budget_blocked_reason=locals().get(
            "current_page_budget_blocked_reason", ""
        ),
        light_content_review_status=locals().get(
            "current_light_content_review_status", ""
        ),
        light_content_review_blocked_reason=locals().get(
            "current_light_content_review_blocked_reason", ""
        ),
        review_blocked_patch_record_path=locals().get(
            "current_review_blocked_patch_record_path", ""
        ),
        review_blocked_patch_contract_path=locals().get(
            "current_review_blocked_patch_contract_path", ""
        ),
        route_audit_path=locals().get("current_route_audit_path", ""),
        publish_bundle_path=locals().get("current_publish_bundle_path", ""),
        route_audit_status=locals().get("current_route_audit_status", ""),
        publish_gate_path=locals().get("current_publish_gate_path", ""),
        gate_decision=locals().get("current_gate_decision", ""),
        publish_blocked_reason=locals().get("current_publish_blocked_reason", ""),
        publish_blocking_issue_count=locals().get(
            "current_publish_blocking_issue_count", 0
        ),
    )
    audit_payload = build_audit_payload(
        paths=paths,
        subflow_states=subflow_states,
        success=final_success,
        reason=final_reason,
        published=final_published,
        review_blocked_patch_record_path=locals().get(
            "current_review_blocked_patch_record_path", ""
        ),
        review_blocked_patch_contract_path=locals().get(
            "current_review_blocked_patch_contract_path", ""
        ),
        route_audit_path=locals().get("current_route_audit_path", ""),
        publish_bundle_path=locals().get("current_publish_bundle_path", ""),
        route_audit_status=locals().get("current_route_audit_status", ""),
        publish_gate_path=locals().get("current_publish_gate_path", ""),
        gate_decision=locals().get("current_gate_decision", ""),
        publish_blocked_reason=locals().get("current_publish_blocked_reason", ""),
        publish_blocking_issue_count=locals().get(
            "current_publish_blocking_issue_count", 0
        ),
        status_payload=status_payload,
    )
    terminal_persist_error = _persist_terminal_outputs(
        paths=paths,
        subflow_states=subflow_states,
        request_payload=request_payload,
        status_payload=status_payload,
        audit_payload=audit_payload,
        reason=final_reason,
        success=final_success,
        published=final_published,
        content_review_patch_contract_path=locals().get(
            "current_content_review_patch_contract_path", ""
        ),
        review_blocked_patch_record_path=locals().get(
            "current_review_blocked_patch_record_path", ""
        ),
        review_blocked_patch_contract_path=locals().get(
            "current_review_blocked_patch_contract_path", ""
        ),
        route_audit_path=locals().get("current_route_audit_path", ""),
        route_audit_status=locals().get("current_route_audit_status", ""),
        publish_bundle_path=locals().get("current_publish_bundle_path", ""),
        publish_gate_path=locals().get("current_publish_gate_path", ""),
        gate_decision=locals().get("current_gate_decision", ""),
        publish_blocked_reason=locals().get("current_publish_blocked_reason", ""),
        publish_blocking_issue_count=locals().get(
            "current_publish_blocking_issue_count", 0
        ),
    )
    if terminal_persist_error:
        recovery_error = terminal_persist_error
        recovery_error += _cleanup_terminal_persistence_outputs_after_failure(
            paths=paths
        )
        current_gate_row = next(
            (
                row
                for row in subflow_states
                if str(row.get("subflow_id", "") or "")
                == "gate_results_publish_status"
            ),
            {},
        )
        if bool(current_gate_row.get("implemented")):
            subflow_states = update_subflow_state(
                subflow_states,
                subflow_id="gate_results_publish_status",
                status="failed",
                inputs_ready=bool(current_gate_row.get("inputs_ready", False)),
                outputs_present=False,
                implemented=True,
                notes=[
                    "gate_results_publish_status final persistence failed: "
                    + recovery_error,
                ],
                output_files=[],
                started_at=str(current_gate_row.get("started_at", "") or ""),
                finished_at=utc_now_iso(),
            )
        current_publish_gate_path = ""
        current_gate_decision = ""
        current_publish_blocked_reason = ""
        current_publish_blocking_issue_count = 0
        final_success = False
        final_published = False
        if final_reason.startswith(PAPER_STAGE_V2_REASON_FAIL_CLOSED):
            final_reason = (
                final_reason
                + " | final_terminal_persist_failed: "
                + recovery_error.strip()
            )
        else:
            final_reason = (
                f"{PAPER_STAGE_V2_REASON_FAIL_CLOSED}: "
                + "final_terminal_persist_failed: "
                + recovery_error.strip()
            )
        if str(locals().get("current_route_audit_status", "") or "").strip():
            try:
                rollback_io_contract = _build_io_contract_with_governance(
                    paths,
                    implemented_subflow_ids=set(
                        _business_subflow_ids_through("gate_results_publish_status")
                    ),
                    materialized_output_files=_materialized_output_files_through(
                        last_subflow_id="route_audit",
                        output_files_by_subflow=materialized_output_files_by_subflow,
                    ),
                )
                _write_json(paths["io_contract_path"], rollback_io_contract)
            except Exception as persist_exc:
                final_reason = (
                    final_reason
                    + " | final_terminal_io_contract_rollback_failed: "
                    + str(persist_exc).strip()
                )
        status_payload = build_status_payload(
            paths=paths,
            subflow_states=subflow_states,
            success=final_success,
            reason=final_reason,
            published=final_published,
            promote_status=locals().get("current_promote_status", ""),
            promote_blocked_reason=locals().get("current_promote_blocked_reason", ""),
            page_budget_status=locals().get("current_page_budget_status", ""),
            page_budget_blocked_reason=locals().get(
                "current_page_budget_blocked_reason", ""
            ),
            light_content_review_status=locals().get(
                "current_light_content_review_status", ""
            ),
            light_content_review_blocked_reason=locals().get(
                "current_light_content_review_blocked_reason", ""
            ),
            review_blocked_patch_record_path=locals().get(
                "current_review_blocked_patch_record_path", ""
            ),
            review_blocked_patch_contract_path=locals().get(
                "current_review_blocked_patch_contract_path", ""
            ),
            route_audit_path=locals().get("current_route_audit_path", ""),
            publish_bundle_path=locals().get("current_publish_bundle_path", ""),
            route_audit_status=locals().get("current_route_audit_status", ""),
            publish_gate_path=current_publish_gate_path,
            gate_decision=current_gate_decision,
            publish_blocked_reason=current_publish_blocked_reason,
            publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        audit_payload = build_audit_payload(
            paths=paths,
            subflow_states=subflow_states,
            success=final_success,
            reason=final_reason,
            published=final_published,
            review_blocked_patch_record_path=locals().get(
                "current_review_blocked_patch_record_path", ""
            ),
            review_blocked_patch_contract_path=locals().get(
                "current_review_blocked_patch_contract_path", ""
            ),
            route_audit_path=locals().get("current_route_audit_path", ""),
            publish_bundle_path=locals().get("current_publish_bundle_path", ""),
            route_audit_status=locals().get("current_route_audit_status", ""),
            publish_gate_path=current_publish_gate_path,
            gate_decision=current_gate_decision,
            publish_blocked_reason=current_publish_blocked_reason,
            publish_blocking_issue_count=current_publish_blocking_issue_count,
            status_payload=status_payload,
        )
        recovery_persist_error = _persist_terminal_outputs(
            paths=paths,
            subflow_states=subflow_states,
            request_payload=request_payload,
            status_payload=status_payload,
            audit_payload=audit_payload,
            reason=final_reason,
            success=final_success,
            published=final_published,
            content_review_patch_contract_path=locals().get(
                "current_content_review_patch_contract_path", ""
            ),
            review_blocked_patch_record_path=locals().get(
                "current_review_blocked_patch_record_path", ""
            ),
            review_blocked_patch_contract_path=locals().get(
                "current_review_blocked_patch_contract_path", ""
            ),
            route_audit_path=locals().get("current_route_audit_path", ""),
            route_audit_status=locals().get("current_route_audit_status", ""),
            publish_bundle_path=locals().get("current_publish_bundle_path", ""),
            publish_gate_path=current_publish_gate_path,
            gate_decision=current_gate_decision,
            publish_blocked_reason=current_publish_blocked_reason,
            publish_blocking_issue_count=current_publish_blocking_issue_count,
        )
        if recovery_persist_error:
            final_reason = (
                final_reason
                + " | final_terminal_recovery_persist_failed: "
                + recovery_persist_error.strip()
            )
            status_payload = build_status_payload(
                paths=paths,
                subflow_states=subflow_states,
                success=final_success,
                reason=final_reason,
                published=final_published,
                promote_status=locals().get("current_promote_status", ""),
                promote_blocked_reason=locals().get(
                    "current_promote_blocked_reason", ""
                ),
                page_budget_status=locals().get("current_page_budget_status", ""),
                page_budget_blocked_reason=locals().get(
                    "current_page_budget_blocked_reason", ""
                ),
                light_content_review_status=locals().get(
                    "current_light_content_review_status", ""
                ),
                light_content_review_blocked_reason=locals().get(
                    "current_light_content_review_blocked_reason", ""
                ),
                review_blocked_patch_record_path=locals().get(
                    "current_review_blocked_patch_record_path", ""
                ),
                review_blocked_patch_contract_path=locals().get(
                    "current_review_blocked_patch_contract_path", ""
                ),
                route_audit_path=locals().get("current_route_audit_path", ""),
                publish_bundle_path=locals().get("current_publish_bundle_path", ""),
                route_audit_status=locals().get("current_route_audit_status", ""),
                publish_gate_path=current_publish_gate_path,
                gate_decision=current_gate_decision,
                publish_blocked_reason=current_publish_blocked_reason,
                publish_blocking_issue_count=current_publish_blocking_issue_count,
            )
            audit_payload = build_audit_payload(
                paths=paths,
                subflow_states=subflow_states,
                success=final_success,
                reason=final_reason,
                published=final_published,
                review_blocked_patch_record_path=locals().get(
                    "current_review_blocked_patch_record_path", ""
                ),
                review_blocked_patch_contract_path=locals().get(
                    "current_review_blocked_patch_contract_path", ""
                ),
                route_audit_path=locals().get("current_route_audit_path", ""),
                publish_bundle_path=locals().get("current_publish_bundle_path", ""),
                route_audit_status=locals().get("current_route_audit_status", ""),
                publish_gate_path=current_publish_gate_path,
                gate_decision=current_gate_decision,
                publish_blocked_reason=current_publish_blocked_reason,
                publish_blocking_issue_count=current_publish_blocking_issue_count,
                status_payload=status_payload,
            )
    return _result_payload(
        paths=paths,
        status_payload=status_payload,
        reason=final_reason,
        success=final_success,
        published=final_published,
        content_review_patch_contract_path=locals().get(
            "current_content_review_patch_contract_path", ""
        ),
        review_blocked_patch_record_path=locals().get(
            "current_review_blocked_patch_record_path", ""
        ),
        review_blocked_patch_contract_path=locals().get(
            "current_review_blocked_patch_contract_path", ""
        ),
    )
