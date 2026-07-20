from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json, atomic_write_text
from core.codex_schema_registry import load_json_schema

from .contracts import (
    PAPER_PACKAGE_ARTIFACT_PLAN_SCHEMA_VERSION,
    PAPER_PACKAGE_CLAIM_GRAPH_SCHEMA_VERSION,
    PAPER_PACKAGE_MANIFEST_SCHEMA_VERSION,
    PAPER_PACKAGE_REGISTRY_SCHEMA_VERSION,
    PAPER_STAGE_V2_ARTIFACT_VISUAL_QA_SCHEMA_VERSION,
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
)
from .evidence_packaging import load_and_validate_evidence_packaging_bundle
from .governance import (
    load_and_validate_governance_bundle,
    load_and_validate_governance_inputs,
)
from .paths import safe_stage_name
from .status import utc_now_iso

_VALID_PLACEMENT_POLICIES = {
    "must_keep_main_text",
    "appendix_allowed",
    "drop_allowed",
}
_VALID_TABLE_COLUMN_POLICIES = {
    "planner_selects_columns_from_evidence_payload",
    "compact_metric_comparison_columns",
    "full_metric_comparison_columns",
    "appendix_reproducibility_columns",
    "not_applicable_for_figure",
    "not_applicable_for_text",
}
_VALID_LABEL_COMPRESSION_POLICIES = {
    "planner_controls_human_readable_labels",
    "compact_human_readable_labels",
    "preserve_evidence_metric_names",
}
_VALID_REVISION_HINT_POLICIES = {
    "planner_records_revision_hints_for_review_retry",
}
_VALID_VISUAL_FORM_POLICIES = {
    "paired_bar_delta",
    "horizontal_bar_delta",
    "grouped_bar",
    "line_trend",
    "table_only",
    "text_only",
    "no_plot",
    "not_applicable_for_table",
    "not_applicable_for_text",
}
_CANONICAL_ARTIFACT_PLAN_SUBFLOW_ID = "artifact_preparation"
_LEGACY_ARTIFACT_PLAN_SUBFLOW_ID = "artifact_planning"
_ARTIFACT_PLANNER_DECISION_CONTRACT_VERSION = "artifact_planner_decision_contract_v1"
_ARTIFACT_PLANNER_DECISION_SCHEMA_VERSION = "artifact_planner_decisions_v1"
_SKILL_OWNED_ARTIFACT_DECISIONS = (
    "placement_policy",
    "visual_form_policy",
    "table_column_policy",
    "table_columns",
    "label_compression_policy",
    "revision_hint_policy",
)
_FIXED_CODE_DERIVED_ARTIFACT_DECISIONS = (
    "artifact_choice",
    "main_vs_appendix_placement",
)
_HOST_OWNED_ARTIFACT_PLANNING_UNIT_FIELDS = (
    "unit_kind",
    "target_section",
    "claim_refs",
    "evidence_refs",
    "required_copied_artifacts",
    "plotting_instructions",
)
_FIXED_CODE_ARTIFACT_CONTROLS = (
    "schema_validation",
    "evidence_id_validation",
    "file_writing",
    "renderer_execution",
    "asset_contract_validation",
    "hash_freeze",
    "fail_closed_gates",
)
_ARTIFACT_PLANNER_ADAPTER_TOP_LEVEL_KEYS = {
    "schema_version",
    "paper_stage_impl",
    "adapter_seam",
    "adapter_scope",
    "adapter_execution_mode",
    "decision_owner",
    "compatibility_status",
    "removal_condition",
    "adapter_input_sha256",
    "planning_policy",
    "planning_units",
    "fallback_source",
}
_ARTIFACT_PLANNER_ADAPTER_OUTPUT_SCHEMA_VERSION = (
    "paper_stage_v2_artifact_planner_adapter_output_v1"
)
_CODEX_COMMAND_EXECUTION_OUTPUT_KEYS = {
    "aggregated_output",
    "command",
    "exit_code",
    "id",
    "status",
    "type",
}
_ARTIFACT_PLANNING_UNIT_KEYS = {
    "artifact_unit_id",
    "unit_kind",
    "target_section",
    "placement_candidate",
    "priority",
    "claim_refs",
    "evidence_refs",
    "required_copied_artifacts",
    "plotting_instructions",
    "status_placeholder",
    "placement_policy",
    "planner_decisions",
}
_ARTIFACT_PLAN_PLOTTING_INSTRUCTION_KEYS = {
    "status",
    "figure_family",
    "supported_visual_form_policies",
    "registry_filter",
}
_ARTIFACT_PLAN_REGISTRY_FILTER_KEYS = {
    "evidence_types",
}
_ARTIFACT_PLANNER_DECISION_KEYS = {
    "schema_version",
    "artifact_choice",
    "main_vs_appendix_placement",
    "visual_form_policy",
    "table_column_policy",
    "table_columns",
    "label_compression_policy",
    "revision_hint_policy",
}
_ARTIFACT_PLAN_TOP_LEVEL_KEYS = {
    "schema_version",
    "paper_stage_impl",
    "subflow_id",
    "generated_at",
    "experiment_id",
    "planning_owner",
    "legacy_subflow_id",
    "legacy_subflow_ids",
    "canonical_subflow_id",
    "compatibility_status",
    "removal_condition",
    "source_package_sha256",
    "planner_adapter_contract",
    "planning_policy",
    "planner_decision_contract",
    "planning_units",
}
_ARTIFACT_PLAN_ADAPTER_CONTRACT_KEYS = {
    "adapter_seam",
    "adapter_input_json",
    "adapter_output_json",
    "adapter_status_json",
    "adapter_scope",
    "adapter_input_sha256",
    "adapter_output_sha256",
    "adapter_execution_mode",
    "compatibility_fallback_used",
    "removal_condition",
}
_ARTIFACT_PLAN_PLANNING_POLICY_KEYS = {
    "must_keep_main_text",
    "appendix_allowed",
    "drop_allowed",
    "core_artifact_labels",
    "waivable_rule_ids",
}
_ARTIFACT_PLAN_DECISION_CONTRACT_KEYS = {
    "schema_version",
    "decision_owner",
    "adapter_scope",
    "skill_owned_decisions",
    "fixed_code_derived_decision_fields",
    "fixed_code_owned_controls",
    "allowed_policy_values",
    "adapter_seam",
    "transition_status",
    "removal_condition",
}
_ARTIFACT_PLAN_CORE_ARTIFACT_LABEL_KEYS = {
    "required_main_text_artifact_classes",
    "preferred_main_text_artifact_classes",
    "preferred_appendix_artifact_classes",
}
_ARTIFACT_PLAN_ALLOWED_POLICY_VALUE_KEYS = {
    "placement_policy",
    "visual_form_policy",
    "table_column_policy",
    "label_compression_policy",
    "revision_hint_policy",
}
_ARTIFACT_PLANNING_PACKAGE_SOURCE_SPECS = (
    ("paper_package_manifest_json", "paper_package_manifest_path"),
    ("paper_package_registry_json", "paper_package_registry_path"),
    ("paper_package_claim_graph_json", "paper_package_claim_graph_path"),
)
_ARTIFACT_PREPARATION_ASSET_CONTRACT_SUMMARY_SCHEMA_VERSION = (
    "paper_stage_v2_artifact_preparation_asset_contract_summary_v1"
)
_ARTIFACT_PREPARATION_CANONICAL_BOUNDARY_OUTPUT_KEYS = (
    "artifact_plan_json",
    "paper_figure_data_json",
    "figure_manifest_json",
    "figure_review_json",
    "artifact_visual_qa_json",
    "figure_cards_manifest_json",
)
_ARTIFACT_PREPARATION_WRITEUP_BOUNDARY_OUTPUT_KEYS = (
    *_ARTIFACT_PREPARATION_CANONICAL_BOUNDARY_OUTPUT_KEYS,
)
_ARTIFACT_PREPARATION_COMPATIBILITY_MIRROR_OUTPUT_KEYS = (
    "paper_package_artifact_plan_json",
    "artifact_planning_bundle_json",
    "plot_bundle_json",
)
ARTIFACT_PLANNER_ADAPTER_OUTPUT_SCHEMA_PATH = (
    Path(__file__).resolve().parents[2]
    / "resources"
    / "codex_schemas"
    / "paper_stage_v2_artifact_planner_adapter_output_schema.json"
)
ARTIFACT_PLANNER_ADAPTER_RETRY_MAX_ATTEMPTS = 2


def _as_dict(value: Any) -> dict[str, Any]:
    return deepcopy(value) if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return deepcopy(value) if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or default).strip()
    return text or default


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _sha256_payload(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _artifact_plan_semantic_payload(payload: dict[str, Any]) -> dict[str, Any]:
    semantic_payload = deepcopy(payload)
    for field_name in (
        "subflow_id",
        "planning_owner",
        "legacy_subflow_id",
        "legacy_subflow_ids",
        "canonical_subflow_id",
        "compatibility_status",
        "removal_condition",
    ):
        semantic_payload.pop(field_name, None)
    return semantic_payload


def _package_source_sha256(paths: dict[str, Path]) -> dict[str, str]:
    return {
        bundle_key: _sha256_payload(_read_json(Path(paths[path_key])))
        for bundle_key, path_key in _ARTIFACT_PLANNING_PACKAGE_SOURCE_SPECS
    }


def _asset_format(path_text: str) -> str:
    return Path(_as_text(path_text)).suffix.lower().lstrip(".")


def _asset_path_values(asset_paths: dict[str, Any]) -> set[str]:
    return {_as_text(value) for value in asset_paths.values() if _as_text(value)}


def _ensure_declared_file_asset(
    *,
    paths: dict[str, Path],
    artifact_id: str,
    asset_key: str,
    asset_path: str,
    asset_paths: dict[str, Any],
    invalid_error_prefix: str,
) -> None:
    if not asset_path:
        return
    if asset_path not in _asset_path_values(asset_paths):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_visual_qa_json:asset_contract:"
            f"semantic_asset_not_declared:{artifact_id}:{asset_key}"
        )
    project_root = Path(paths["project_dir"]).resolve()
    resolved_path = (project_root / asset_path).resolve()
    if project_root not in (resolved_path, *resolved_path.parents):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_visual_qa_json:asset_contract:"
            f"semantic_asset_outside_project:{artifact_id}:{asset_key}"
        )
    if not resolved_path.is_file():
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_visual_qa_json:asset_contract:"
            f"semantic_asset_missing:{artifact_id}:{asset_key}"
        )


def _asset_contract_error(
    *,
    invalid_error_prefix: str,
    artifact_id: str,
    issue: str,
) -> RuntimeError:
    return RuntimeError(
        f"{invalid_error_prefix}:artifact_visual_qa_json:asset_contract:"
        f"{issue}:{artifact_id}"
    )


def _is_method_overview_artifact(artifact: dict[str, Any]) -> bool:
    artifact_id = _as_text(artifact.get("artifact_id", "")).lower()
    section_key = _as_text(artifact.get("section_key", "")).lower()
    return artifact_id == "main_method_overview" or (
        "method" in artifact_id and section_key == "methodology"
    )


def _figure_fallback_reason(artifact: dict[str, Any]) -> str:
    if not _is_method_overview_artifact(artifact):
        return ""
    asset_semantics = _as_dict(artifact.get("asset_semantics", {}))
    preview_asset_path = _as_text(artifact.get("preview_asset_path", ""))
    editable_sidecar_path = _as_text(artifact.get("editable_sidecar_path", ""))
    asset_generation_backend = _as_text(artifact.get("asset_generation_backend", ""))
    if not preview_asset_path:
        return ""
    if bool(asset_semantics.get("raster_backed", False)) or (
        asset_generation_backend == "direct_image_generation"
    ):
        return "method_overview_raster_preview_only"
    if _asset_format(editable_sidecar_path) == "svg":
        return "method_overview_editable_svg_without_pdf"
    return ""


def _build_asset_contract_summary(
    *,
    paths: dict[str, Path],
    artifact_visual_qa_payload: dict[str, Any],
    invalid_error_prefix: str,
) -> dict[str, Any]:
    visual_artifacts = [
        dict(item)
        for item in _as_list(artifact_visual_qa_payload.get("visual_artifacts", []))
        if isinstance(item, dict) and bool(item.get("approved", False))
    ]
    approved_artifacts: list[dict[str, Any]] = []
    fallback_artifact_ids: list[str] = []
    preview_only_artifact_ids: list[str] = []
    counts = {
        "approved_figure_count": 0,
        "approved_table_count": 0,
        "canonical_asset_count": 0,
        "data_asset_count": 0,
        "preview_asset_count": 0,
        "editable_sidecar_count": 0,
        "explicit_fallback_count": 0,
    }

    for artifact in visual_artifacts:
        artifact_id = _as_text(artifact.get("artifact_id", ""))
        artifact_kind = _as_text(artifact.get("artifact_kind", "")).lower()
        role = _as_text(artifact.get("role", "")).lower()
        section_key = _as_text(artifact.get("section_key", ""))
        review_status = _as_text(artifact.get("review_status", ""))
        asset_paths = _as_dict(artifact.get("asset_paths", {}))
        asset_semantics = _as_dict(artifact.get("asset_semantics", {}))
        canonical_asset_path = _as_text(artifact.get("canonical_asset_path", ""))
        data_asset_path = _as_text(artifact.get("data_asset_path", ""))
        preview_asset_path = _as_text(artifact.get("preview_asset_path", ""))
        editable_sidecar_path = _as_text(artifact.get("editable_sidecar_path", ""))
        asset_generation_backend = _as_text(
            artifact.get("asset_generation_backend", "")
        )
        for asset_key, asset_path in (
            ("canonical_asset_path", canonical_asset_path),
            ("data_asset_path", data_asset_path),
            ("preview_asset_path", preview_asset_path),
            ("editable_sidecar_path", editable_sidecar_path),
        ):
            _ensure_declared_file_asset(
                paths=paths,
                artifact_id=artifact_id,
                asset_key=asset_key,
                asset_path=asset_path,
                asset_paths=asset_paths,
                invalid_error_prefix=invalid_error_prefix,
            )

        asset_contract_status = "satisfied"
        fallback_reason = ""
        canonical_asset_format = _asset_format(canonical_asset_path)
        data_asset_format = _asset_format(data_asset_path)
        preview_asset_format = _asset_format(preview_asset_path)
        editable_sidecar_format = _asset_format(editable_sidecar_path)

        if artifact_kind == "table":
            counts["approved_table_count"] += 1
            if not canonical_asset_path:
                raise _asset_contract_error(
                    invalid_error_prefix=invalid_error_prefix,
                    artifact_id=artifact_id,
                    issue="table_canonical_asset_path",
                )
            if canonical_asset_format != "tex":
                raise _asset_contract_error(
                    invalid_error_prefix=invalid_error_prefix,
                    artifact_id=artifact_id,
                    issue="table_canonical_asset_format",
                )
            if not data_asset_path:
                raise _asset_contract_error(
                    invalid_error_prefix=invalid_error_prefix,
                    artifact_id=artifact_id,
                    issue="table_data_asset_path",
                )
            if data_asset_format != "csv":
                raise _asset_contract_error(
                    invalid_error_prefix=invalid_error_prefix,
                    artifact_id=artifact_id,
                    issue="table_data_asset_format",
                )
            if preview_asset_path and preview_asset_format != "png":
                raise _asset_contract_error(
                    invalid_error_prefix=invalid_error_prefix,
                    artifact_id=artifact_id,
                    issue="table_preview_asset_format",
                )
        elif artifact_kind == "figure":
            counts["approved_figure_count"] += 1
            if canonical_asset_path:
                if canonical_asset_format != "pdf":
                    raise _asset_contract_error(
                        invalid_error_prefix=invalid_error_prefix,
                        artifact_id=artifact_id,
                        issue="figure_canonical_asset_format",
                    )
                if preview_asset_path and preview_asset_format != "png":
                    raise _asset_contract_error(
                        invalid_error_prefix=invalid_error_prefix,
                        artifact_id=artifact_id,
                        issue="figure_preview_asset_format",
                    )
                if editable_sidecar_path and editable_sidecar_format != "svg":
                    raise _asset_contract_error(
                        invalid_error_prefix=invalid_error_prefix,
                        artifact_id=artifact_id,
                        issue="figure_editable_sidecar_format",
                    )
            else:
                fallback_reason = _figure_fallback_reason(artifact)
                if not fallback_reason:
                    raise _asset_contract_error(
                        invalid_error_prefix=invalid_error_prefix,
                        artifact_id=artifact_id,
                        issue="figure_canonical_asset_path",
                    )
                asset_contract_status = "explicit_fallback"
                fallback_artifact_ids.append(artifact_id)
                if preview_asset_path and preview_asset_format != "png":
                    raise _asset_contract_error(
                        invalid_error_prefix=invalid_error_prefix,
                        artifact_id=artifact_id,
                        issue="figure_preview_asset_format",
                    )
        else:
            raise _asset_contract_error(
                invalid_error_prefix=invalid_error_prefix,
                artifact_id=artifact_id,
                issue="artifact_kind",
            )

        if canonical_asset_path:
            counts["canonical_asset_count"] += 1
        if data_asset_path:
            counts["data_asset_count"] += 1
        if preview_asset_path:
            counts["preview_asset_count"] += 1
        if editable_sidecar_path:
            counts["editable_sidecar_count"] += 1
        if asset_contract_status == "explicit_fallback":
            counts["explicit_fallback_count"] += 1
        if preview_asset_path and not canonical_asset_path:
            preview_only_artifact_ids.append(artifact_id)

        approved_artifacts.append(
            {
                "artifact_id": artifact_id,
                "artifact_kind": artifact_kind,
                "role": role,
                "section_key": section_key,
                "review_status": review_status,
                "asset_contract_status": asset_contract_status,
                "fallback_reason": fallback_reason,
                "canonical_asset_path": canonical_asset_path,
                "canonical_asset_format": canonical_asset_format,
                "data_asset_path": data_asset_path,
                "data_asset_format": data_asset_format,
                "preview_asset_path": preview_asset_path,
                "preview_asset_format": preview_asset_format,
                "editable_sidecar_path": editable_sidecar_path,
                "editable_sidecar_format": editable_sidecar_format,
                "asset_generation_backend": asset_generation_backend,
                "raster_backed": bool(asset_semantics.get("raster_backed", False)),
            }
        )

    return {
        "schema_version": _ARTIFACT_PREPARATION_ASSET_CONTRACT_SUMMARY_SCHEMA_VERSION,
        "source_artifact_visual_qa_sha256": _sha256_payload(
            artifact_visual_qa_payload
        ),
        "rules": {
            "table_canonical_asset_format": "tex",
            "table_data_asset_format": "csv",
            "table_preview_asset_format": "png",
            "data_figure_canonical_asset_format": "pdf",
            "figure_editable_sidecar_format": "svg",
            "figure_preview_asset_format": "png",
            "png_role": "preview_only",
        },
        "approved_artifact_count": len(approved_artifacts),
        **counts,
        "fallback_artifact_ids": fallback_artifact_ids,
        "preview_only_artifact_ids": preview_only_artifact_ids,
        "approved_artifacts": approved_artifacts,
    }


def _visual_qa_summary_from_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "reviewed_visual_artifact_count": int(
            payload.get("reviewed_visual_artifact_count", 0) or 0
        ),
        "missing_review_ids": _as_list(payload.get("missing_review_ids", [])),
        "qa_gate_blocking_ids": _as_list(payload.get("qa_gate_blocking_ids", [])),
        "approved_main_figure_ids": _as_list(
            payload.get("approved_main_figure_ids", [])
        ),
        "approved_appendix_figure_ids": _as_list(
            payload.get("approved_appendix_figure_ids", [])
        ),
        "approved_main_table_ids": _as_list(
            payload.get("approved_main_table_ids", [])
        ),
        "approved_appendix_table_ids": _as_list(
            payload.get("approved_appendix_table_ids", [])
        ),
        "blocked_visual_ids": _as_list(payload.get("blocked_visual_ids", [])),
    }


def _artifact_review_adapter_summary_from_payload(payload: dict[str, Any]) -> dict[str, Any]:
    review_advisor = _as_dict(payload.get("review_advisor", {}))
    advice_summary = _as_dict(review_advisor.get("advice_summary", {}))
    artifact_reviews = [
        {
            "artifact_id": _as_text(row.get("artifact_id", "")),
            "affected_artifact_ids": _required_string_list(
                [_as_text(item) for item in _as_list(row.get("affected_artifact_ids", []))]
            ),
            "source_evidence_ids": _required_string_list(
                [_as_text(item) for item in _as_list(row.get("source_evidence_ids", []))]
            ),
            "review_status": _as_text(row.get("review_status", "")),
            "problems": _required_string_list(
                [_as_text(item) for item in _as_list(row.get("problems", []))]
            ),
            "revision_actions": _required_string_list(
                [_as_text(item) for item in _as_list(row.get("revision_actions", []))]
            ),
            "label_compression_suggestions": _required_string_list(
                [
                    _as_text(item)
                    for item in _as_list(row.get("label_compression_suggestions", []))
                ]
            ),
            "table_vs_figure_recommendation": _as_text(
                row.get("table_vs_figure_recommendation", "")
            ),
            "split_panel_or_appendix_suggestion": _as_text(
                row.get("split_panel_or_appendix_suggestion", "")
            ),
        }
        for row in _as_list(advice_summary.get("artifact_reviews", []))
        if isinstance(row, dict) and _as_text(row.get("artifact_id", ""))
    ]
    return {
        "schema_version": "paper_stage_v2_artifact_review_advice_summary_v1",
        "adapter_seam": _as_text(
            advice_summary.get(
                "adapter_seam",
                review_advisor.get("adapter_seam", ""),
            )
        ),
        "adapter_scope": _as_text(
            advice_summary.get(
                "adapter_scope",
                review_advisor.get("adapter_scope", ""),
            )
        ),
        "review_status": _as_text(advice_summary.get("review_status", "")),
        "artifact_review_count": int(
            advice_summary.get("artifact_review_count", 0) or 0
        ),
        "status_counts": _as_dict(advice_summary.get("status_counts", {})),
        "affected_artifact_ids": _as_list(
            advice_summary.get("affected_artifact_ids", [])
        ),
        "source_evidence_ids": _as_list(advice_summary.get("source_evidence_ids", [])),
        "artifact_reviews": artifact_reviews,
    }


def _compatibility_bundle_status(path: Path) -> str:
    return "validated" if path.is_file() else "not_materialized"


def _compatibility_artifact_plan_status(paths: dict[str, Path]) -> str:
    return (
        "validated"
        if Path(paths["paper_package_artifact_plan_path"]).is_file()
        else "not_materialized"
    )


def _compatibility_bundle_audit_row(
    *,
    path: Path,
    status: str,
    canonical_owner_subflow_id: str,
    compatibility_owner_subflow_id: str,
    canonical_internal_step_id: str,
    compatibility_helper_entrypoint: str = "",
    canonical_entrypoint: str = "",
    removal_condition: str,
) -> dict[str, Any]:
    payload = _read_json(path) if status == "validated" else {}
    row = {
        "path": str(path),
        "status": status,
        "source_role": "compatibility_audit_only",
        "completion_contract_participation": "excluded_from_canonical_completion",
        "canonical_owner_subflow_id": canonical_owner_subflow_id,
        "compatibility_owner_subflow_id": compatibility_owner_subflow_id,
        "canonical_internal_step_id": canonical_internal_step_id,
        "sha256": _sha256_payload(payload) if payload else "",
        "removal_condition": removal_condition,
    }
    if compatibility_helper_entrypoint:
        row["compatibility_helper_entrypoint"] = compatibility_helper_entrypoint
    if canonical_entrypoint:
        row["canonical_entrypoint"] = canonical_entrypoint
    return row


def _required_json(
    *,
    path: Path,
    label: str,
    expected_schema_version: str,
) -> dict[str, Any]:
    payload = _read_json(path)
    if not payload:
        raise RuntimeError(f"artifact_planning_missing_or_invalid_input:{label}")
    if _as_text(payload.get("schema_version", "")) != expected_schema_version:
        raise RuntimeError(
            "artifact_planning_schema_mismatch:"
            + f"{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
        )
    return payload


def _required_string_list(values: list[str]) -> list[str]:
    normalized: list[str] = []
    for item in values:
        text = _as_text(item)
        if text and text not in normalized:
            normalized.append(text)
    return normalized


def _strict_string(
    value: Any,
    *,
    error_label: str,
    allow_empty: bool = False,
) -> str:
    if not isinstance(value, str):
        raise RuntimeError(error_label)
    text = value.strip()
    if not allow_empty and not text:
        raise RuntimeError(error_label)
    return text


def _strict_string_list(value: Any, *, error_label: str) -> list[str]:
    if not isinstance(value, list):
        raise RuntimeError(error_label)
    normalized: list[str] = []
    for item in value:
        text = _strict_string(item, error_label=error_label)
        if text in normalized:
            raise RuntimeError(error_label)
        normalized.append(text)
    return normalized


def _unexpected_keys(payload: dict[str, Any], allowed_keys: set[str]) -> list[str]:
    return sorted(str(key) for key in payload if str(key) not in allowed_keys)


def _reject_open_ended_artifact_review_advice_fields(advice_summary: dict[str, Any]) -> None:
    forbidden_review_keys = {
        "next_step",
        "optimization_direction",
        "future_work",
        "next_step_advice",
        "future_optimization_advice",
    }
    for index, review in enumerate(_as_list(advice_summary.get("artifact_reviews", []))):
        if not isinstance(review, dict):
            continue
        review_keys = {str(key).strip() for key in review if str(key).strip()}
        if review_keys & forbidden_review_keys:
            raise RuntimeError(
                "writeup_input_materialization_artifact_review_advice_invalid:"
                f"artifact_reviews[{index}]:open_ended_recommendation_field"
            )


def _require_string_list_field(
    payload: dict[str, Any],
    field_name: str,
    *,
    error_prefix: str,
) -> list[str]:
    return _strict_string_list(
        payload.get(field_name),
        error_label=f"{error_prefix}:{field_name}",
    )


def _supported_visual_form_policies(unit: dict[str, Any]) -> list[str]:
    plotting_instructions = _as_dict(unit.get("plotting_instructions", {}))
    explicit = _required_string_list(
        [
            _as_text(item)
            for item in _as_list(
                plotting_instructions.get("supported_visual_form_policies", [])
            )
        ]
    )
    if explicit:
        return explicit
    unit_kind = _as_text(unit.get("unit_kind", ""))
    if unit_kind == "table":
        return ["not_applicable_for_table"]
    if unit_kind in {"planned_figure", "figure"}:
        return ["paired_bar_delta", "horizontal_bar_delta", "grouped_bar", "line_trend", "no_plot"]
    return ["not_applicable_for_text"]


def validate_artifact_plan_payload(
    payload: dict[str, Any],
    *,
    error_prefix: str,
) -> None:
    allowed_top_level_keys = set(_ARTIFACT_PLAN_TOP_LEVEL_KEYS)
    subflow_id = _strict_string(
        payload.get("subflow_id"),
        error_label=f"{error_prefix}:subflow_id",
    )
    if subflow_id == _CANONICAL_ARTIFACT_PLAN_SUBFLOW_ID:
        allowed_top_level_keys.discard("canonical_subflow_id")
    unexpected_payload_keys = _unexpected_keys(payload, allowed_top_level_keys)
    if unexpected_payload_keys:
        raise RuntimeError(
            f"{error_prefix}:unexpected_keys:" + ",".join(unexpected_payload_keys)
        )
    if (
        _strict_string(payload.get("schema_version"), error_label=f"{error_prefix}:schema_version")
        != PAPER_PACKAGE_ARTIFACT_PLAN_SCHEMA_VERSION
    ):
        raise RuntimeError(f"{error_prefix}:schema_version")
    if subflow_id not in {
        _CANONICAL_ARTIFACT_PLAN_SUBFLOW_ID,
        _LEGACY_ARTIFACT_PLAN_SUBFLOW_ID,
    }:
        raise RuntimeError(f"{error_prefix}:subflow_id")
    _strict_string(
        payload.get("paper_stage_impl"),
        error_label=f"{error_prefix}:paper_stage_impl",
    )
    _strict_string(payload.get("generated_at"), error_label=f"{error_prefix}:generated_at")
    _strict_string(payload.get("experiment_id"), error_label=f"{error_prefix}:experiment_id")
    _strict_string(
        payload.get("removal_condition"),
        error_label=f"{error_prefix}:removal_condition",
    )
    planning_owner = _strict_string(
        payload.get("planning_owner"),
        error_label=f"{error_prefix}:planning_owner",
    )
    if planning_owner != subflow_id:
        raise RuntimeError(f"{error_prefix}:planning_owner")
    if subflow_id == _CANONICAL_ARTIFACT_PLAN_SUBFLOW_ID:
        if _strict_string(
            payload.get("legacy_subflow_id"),
            error_label=f"{error_prefix}:legacy_subflow_id",
        ) != (
            _LEGACY_ARTIFACT_PLAN_SUBFLOW_ID
        ):
            raise RuntimeError(f"{error_prefix}:legacy_subflow_id")
        if _strict_string_list(
            payload.get("legacy_subflow_ids"),
            error_label=f"{error_prefix}:legacy_subflow_ids",
        ) != [
            _LEGACY_ARTIFACT_PLAN_SUBFLOW_ID
        ]:
            raise RuntimeError(f"{error_prefix}:legacy_subflow_ids")
        if _strict_string(
            payload.get("compatibility_status"),
            error_label=f"{error_prefix}:compatibility_status",
        ) != (
            "temporary_legacy_artifact_plan_alias"
        ):
            raise RuntimeError(f"{error_prefix}:compatibility_status")
    elif (
        _strict_string(
            payload.get("canonical_subflow_id"),
            error_label=f"{error_prefix}:canonical_subflow_id",
        )
        != _CANONICAL_ARTIFACT_PLAN_SUBFLOW_ID
    ):
        raise RuntimeError(f"{error_prefix}:canonical_subflow_id")
    source_package_sha256 = _as_dict(payload.get("source_package_sha256", {}))
    if set(source_package_sha256.keys()) != {
        item[0] for item in _ARTIFACT_PLANNING_PACKAGE_SOURCE_SPECS
    }:
        raise RuntimeError(f"{error_prefix}:source_package_sha256")
    for source_key, source_sha in source_package_sha256.items():
        _strict_string(
            source_sha,
            error_label=f"{error_prefix}:source_package_sha256:{source_key}",
        )

    planner_adapter_contract = _as_dict(payload.get("planner_adapter_contract", {}))
    if not planner_adapter_contract:
        raise RuntimeError(f"{error_prefix}:planner_adapter_contract")
    unexpected_adapter_contract_keys = _unexpected_keys(
        planner_adapter_contract,
        _ARTIFACT_PLAN_ADAPTER_CONTRACT_KEYS,
    )
    if unexpected_adapter_contract_keys:
        raise RuntimeError(
            f"{error_prefix}:planner_adapter_contract:unexpected_keys:"
            + ",".join(unexpected_adapter_contract_keys)
        )
    if _strict_string(
        planner_adapter_contract.get("adapter_seam"),
        error_label=f"{error_prefix}:planner_adapter_contract:adapter_seam",
    ) != (
        "artifact_preparation_internal_planner_adapter"
    ):
        raise RuntimeError(f"{error_prefix}:planner_adapter_contract:adapter_seam")
    for path_key in (
        "adapter_input_json",
        "adapter_output_json",
        "adapter_status_json",
    ):
        _strict_string(
            planner_adapter_contract.get(path_key),
            error_label=f"{error_prefix}:planner_adapter_contract:{path_key}",
        )
    for sha_key in ("adapter_input_sha256", "adapter_output_sha256"):
        _strict_string(
            planner_adapter_contract.get(sha_key),
            error_label=f"{error_prefix}:planner_adapter_contract:{sha_key}",
        )
    adapter_execution_mode = _strict_string(
        planner_adapter_contract.get("adapter_execution_mode"),
        error_label=f"{error_prefix}:planner_adapter_contract:adapter_execution_mode",
    )
    if adapter_execution_mode not in {
        "codex_skill_adapter_output",
        "compatibility_deterministic_fallback",
    }:
        raise RuntimeError(
            f"{error_prefix}:planner_adapter_contract:adapter_execution_mode"
        )
    if _strict_string(
        planner_adapter_contract.get("adapter_scope"),
        error_label=f"{error_prefix}:planner_adapter_contract:adapter_scope",
    ) != (
        "planning_decisions_only"
    ):
        raise RuntimeError(f"{error_prefix}:planner_adapter_contract:adapter_scope")
    compatibility_fallback_used = planner_adapter_contract.get(
        "compatibility_fallback_used",
        False,
    )
    if not isinstance(compatibility_fallback_used, bool):
        raise RuntimeError(
            f"{error_prefix}:planner_adapter_contract:compatibility_fallback_used"
        )
    if compatibility_fallback_used:
        if adapter_execution_mode != (
            "compatibility_deterministic_fallback"
        ):
            raise RuntimeError(
                f"{error_prefix}:planner_adapter_contract:compatibility_fallback_used"
            )
        _strict_string(
            planner_adapter_contract.get("removal_condition"),
            error_label=f"{error_prefix}:planner_adapter_contract:removal_condition",
        )
    else:
        _strict_string(
            planner_adapter_contract.get("removal_condition"),
            error_label=f"{error_prefix}:planner_adapter_contract:removal_condition",
            allow_empty=True,
        )

    planning_policy = _as_dict(payload.get("planning_policy", {}))
    if not planning_policy:
        raise RuntimeError(f"{error_prefix}:planning_policy")
    unexpected_planning_policy_keys = _unexpected_keys(
        planning_policy,
        _ARTIFACT_PLAN_PLANNING_POLICY_KEYS,
    )
    if unexpected_planning_policy_keys:
        raise RuntimeError(
            f"{error_prefix}:planning_policy:unexpected_keys:"
            + ",".join(unexpected_planning_policy_keys)
        )
    core_artifact_labels = _as_dict(planning_policy.get("core_artifact_labels", {}))
    unexpected_core_artifact_label_keys = _unexpected_keys(
        core_artifact_labels,
        _ARTIFACT_PLAN_CORE_ARTIFACT_LABEL_KEYS,
    )
    if unexpected_core_artifact_label_keys:
        raise RuntimeError(
            f"{error_prefix}:planning_policy:core_artifact_labels:"
            "unexpected_keys:"
            + ",".join(unexpected_core_artifact_label_keys)
        )
    for label_key in _ARTIFACT_PLAN_CORE_ARTIFACT_LABEL_KEYS:
        _strict_string_list(
            core_artifact_labels.get(label_key),
            error_label=(
                f"{error_prefix}:planning_policy:core_artifact_labels:{label_key}"
            ),
        )
    planner_decision_contract = _as_dict(payload.get("planner_decision_contract", {}))
    if not planner_decision_contract:
        raise RuntimeError(f"{error_prefix}:planner_decision_contract")
    unexpected_decision_contract_keys = _unexpected_keys(
        planner_decision_contract,
        _ARTIFACT_PLAN_DECISION_CONTRACT_KEYS,
    )
    if unexpected_decision_contract_keys:
        raise RuntimeError(
            f"{error_prefix}:planner_decision_contract:unexpected_keys:"
            + ",".join(unexpected_decision_contract_keys)
        )
    allowed_policy_values = _as_dict(
        planner_decision_contract.get("allowed_policy_values", {})
    )
    unexpected_allowed_policy_value_keys = _unexpected_keys(
        allowed_policy_values,
        _ARTIFACT_PLAN_ALLOWED_POLICY_VALUE_KEYS,
    )
    if unexpected_allowed_policy_value_keys:
        raise RuntimeError(
            f"{error_prefix}:planner_decision_contract:allowed_policy_values:"
            "unexpected_keys:"
            + ",".join(unexpected_allowed_policy_value_keys)
        )
    expected_allowed_policy_values = {
        "visual_form_policy": sorted(_VALID_VISUAL_FORM_POLICIES),
        "table_column_policy": sorted(_VALID_TABLE_COLUMN_POLICIES),
        "label_compression_policy": sorted(_VALID_LABEL_COMPRESSION_POLICIES),
        "revision_hint_policy": sorted(_VALID_REVISION_HINT_POLICIES),
    }
    for policy_key, expected_policy_values in expected_allowed_policy_values.items():
        if _strict_string_list(
            allowed_policy_values.get(policy_key),
            error_label=(
                f"{error_prefix}:planner_decision_contract:"
                f"allowed_policy_values:{policy_key}"
            ),
        ) != expected_policy_values:
            raise RuntimeError(
                f"{error_prefix}:planner_decision_contract:"
                f"allowed_policy_values:{policy_key}"
            )
    if _strict_string(
        planner_decision_contract.get("schema_version"),
        error_label=f"{error_prefix}:planner_decision_contract:schema_version",
    ) != (
        _ARTIFACT_PLANNER_DECISION_CONTRACT_VERSION
    ):
        raise RuntimeError(f"{error_prefix}:planner_decision_contract:schema_version")
    if _strict_string(
        planner_decision_contract.get("decision_owner"),
        error_label=f"{error_prefix}:planner_decision_contract:decision_owner",
    ) != (
        "artifact_preparation_planner"
    ):
        raise RuntimeError(f"{error_prefix}:planner_decision_contract:decision_owner")
    if _strict_string(
        planner_decision_contract.get("adapter_scope"),
        error_label=f"{error_prefix}:planner_decision_contract:adapter_scope",
    ) != "planning_decisions_only":
        raise RuntimeError(f"{error_prefix}:planner_decision_contract:adapter_scope")
    if _strict_string(
        planner_decision_contract.get("adapter_seam"),
        error_label=f"{error_prefix}:planner_decision_contract:adapter_seam",
    ) != "artifact_preparation_internal_planner_adapter":
        raise RuntimeError(f"{error_prefix}:planner_decision_contract:adapter_seam")
    if _strict_string(
        planner_decision_contract.get("transition_status"),
        error_label=f"{error_prefix}:planner_decision_contract:transition_status",
    ) != "adapter_output_required_or_explicit_compatibility_fallback":
        raise RuntimeError(f"{error_prefix}:planner_decision_contract:transition_status")
    _strict_string(
        planner_decision_contract.get("removal_condition"),
        error_label=f"{error_prefix}:planner_decision_contract:removal_condition",
    )
    if _strict_string_list(
        planner_decision_contract.get("skill_owned_decisions"),
        error_label=(
            f"{error_prefix}:planner_decision_contract:skill_owned_decisions"
        ),
    ) != list(_SKILL_OWNED_ARTIFACT_DECISIONS):
        raise RuntimeError(
            f"{error_prefix}:planner_decision_contract:skill_owned_decisions"
        )
    if _strict_string_list(
        planner_decision_contract.get("fixed_code_derived_decision_fields"),
        error_label=(
            f"{error_prefix}:planner_decision_contract:"
            "fixed_code_derived_decision_fields"
        ),
    ) != list(_FIXED_CODE_DERIVED_ARTIFACT_DECISIONS):
        raise RuntimeError(
            f"{error_prefix}:planner_decision_contract:"
            "fixed_code_derived_decision_fields"
        )
    if _strict_string_list(
        planner_decision_contract.get("fixed_code_owned_controls"),
        error_label=(
            f"{error_prefix}:planner_decision_contract:fixed_code_owned_controls"
        ),
    ) != list(_FIXED_CODE_ARTIFACT_CONTROLS):
        raise RuntimeError(
            f"{error_prefix}:planner_decision_contract:fixed_code_owned_controls"
        )
    _strict_string_list(
        planning_policy.get("waivable_rule_ids"),
        error_label=f"{error_prefix}:planning_policy:waivable_rule_ids",
    )
    policy_lists = {
        policy_name: _require_string_list_field(
            planning_policy,
            policy_name,
            error_prefix=error_prefix,
        )
        for policy_name in _VALID_PLACEMENT_POLICIES
    }

    planning_units = _as_list(payload.get("planning_units", []))
    if not planning_units:
        raise RuntimeError(f"{error_prefix}:planning_units")
    unit_ids_by_policy: dict[str, list[str]] = {name: [] for name in _VALID_PLACEMENT_POLICIES}
    seen_unit_ids: set[str] = set()
    for index, unit in enumerate(planning_units):
        if not isinstance(unit, dict):
            raise RuntimeError(f"{error_prefix}:planning_units[{index}]")
        unexpected_unit_keys = _unexpected_keys(unit, _ARTIFACT_PLANNING_UNIT_KEYS)
        if unexpected_unit_keys:
            raise RuntimeError(
                f"{error_prefix}:planning_units[{index}]:unexpected_keys:"
                + ",".join(unexpected_unit_keys)
            )
        unit_id = _strict_string(
            unit.get("artifact_unit_id"),
            error_label=f"{error_prefix}:artifact_unit_id",
        )
        if unit_id in seen_unit_ids:
            raise RuntimeError(f"{error_prefix}:duplicate_artifact_unit_id")
        seen_unit_ids.add(unit_id)
        unit_kind = _strict_string(
            unit.get("unit_kind"),
            error_label=f"{error_prefix}:unit_kind",
        )
        _strict_string(
            unit.get("target_section"),
            error_label=f"{error_prefix}:target_section",
        )
        _strict_string_list(
            unit.get("claim_refs"),
            error_label=f"{error_prefix}:claim_refs",
        )
        _strict_string_list(
            unit.get("evidence_refs"),
            error_label=f"{error_prefix}:evidence_refs",
        )
        _strict_string_list(
            unit.get("required_copied_artifacts"),
            error_label=f"{error_prefix}:required_copied_artifacts",
        )
        plotting_instructions = _as_dict(unit.get("plotting_instructions", {}))
        if not plotting_instructions:
            raise RuntimeError(f"{error_prefix}:plotting_instructions")
        unexpected_plotting_instruction_keys = _unexpected_keys(
            plotting_instructions,
            _ARTIFACT_PLAN_PLOTTING_INSTRUCTION_KEYS,
        )
        if unexpected_plotting_instruction_keys:
            raise RuntimeError(
                f"{error_prefix}:plotting_instructions:unexpected_keys:"
                + ",".join(unexpected_plotting_instruction_keys)
            )
        _strict_string(
            plotting_instructions.get("status"),
            error_label=f"{error_prefix}:plotting_instructions:status",
        )
        if "figure_family" in plotting_instructions:
            _strict_string(
                plotting_instructions.get("figure_family"),
                error_label=f"{error_prefix}:plotting_instructions:figure_family",
            )
        _strict_string_list(
            plotting_instructions.get("supported_visual_form_policies"),
            error_label=(
                f"{error_prefix}:plotting_instructions:"
                "supported_visual_form_policies"
            ),
        )
        if "registry_filter" in plotting_instructions:
            registry_filter = _as_dict(plotting_instructions.get("registry_filter", {}))
            if not registry_filter:
                raise RuntimeError(f"{error_prefix}:plotting_instructions:registry_filter")
            unexpected_registry_filter_keys = _unexpected_keys(
                registry_filter,
                _ARTIFACT_PLAN_REGISTRY_FILTER_KEYS,
            )
            if unexpected_registry_filter_keys:
                raise RuntimeError(
                    f"{error_prefix}:plotting_instructions:registry_filter:"
                    "unexpected_keys:"
                    + ",".join(unexpected_registry_filter_keys)
                )
            _strict_string_list(
                registry_filter.get("evidence_types"),
                error_label=(
                    f"{error_prefix}:plotting_instructions:"
                    "registry_filter:evidence_types"
                ),
            )
        placement_policy = _strict_string(
            unit.get("placement_policy"),
            error_label=f"{error_prefix}:placement_policy",
        )
        if placement_policy not in _VALID_PLACEMENT_POLICIES:
            raise RuntimeError(f"{error_prefix}:placement_policy")
        planner_decisions = _as_dict(unit.get("planner_decisions", {}))
        if not planner_decisions:
            raise RuntimeError(f"{error_prefix}:planner_decisions")
        unexpected_decision_keys = _unexpected_keys(
            planner_decisions,
            _ARTIFACT_PLANNER_DECISION_KEYS,
        )
        if unexpected_decision_keys:
            raise RuntimeError(
                f"{error_prefix}:planning_units[{index}]:planner_decisions:"
                "unexpected_keys:"
                + ",".join(unexpected_decision_keys)
            )
        if _strict_string(
            planner_decisions.get("schema_version"),
            error_label=f"{error_prefix}:planner_decisions:schema_version",
        ) != (
            _ARTIFACT_PLANNER_DECISION_SCHEMA_VERSION
        ):
            raise RuntimeError(f"{error_prefix}:planner_decisions:schema_version")
        artifact_choice = _strict_string(
            planner_decisions.get("artifact_choice"),
            error_label=f"{error_prefix}:planner_decisions:artifact_choice",
        )
        if artifact_choice != unit_kind:
            raise RuntimeError(f"{error_prefix}:planner_decisions:artifact_choice")
        main_vs_appendix_placement = _strict_string(
            planner_decisions.get("main_vs_appendix_placement"),
            error_label=(
                f"{error_prefix}:planner_decisions:main_vs_appendix_placement"
            ),
        )
        if main_vs_appendix_placement != placement_policy:
            raise RuntimeError(
                f"{error_prefix}:planner_decisions:main_vs_appendix_placement"
            )
        for decision_key in (
            "visual_form_policy",
            "table_column_policy",
            "label_compression_policy",
            "revision_hint_policy",
        ):
            _strict_string(
                planner_decisions.get(decision_key),
                error_label=f"{error_prefix}:planner_decisions:{decision_key}",
            )
        visual_form_policy = _strict_string(
            planner_decisions.get("visual_form_policy"),
            error_label=f"{error_prefix}:planner_decisions:visual_form_policy",
        )
        if visual_form_policy not in _VALID_VISUAL_FORM_POLICIES:
            raise RuntimeError(
                f"{error_prefix}:planner_decisions:visual_form_policy"
            )
        if visual_form_policy not in _supported_visual_form_policies(unit):
            raise RuntimeError(
                f"{error_prefix}:planner_decisions:visual_form_policy"
            )
        table_column_policy = _strict_string(
            planner_decisions.get("table_column_policy"),
            error_label=f"{error_prefix}:planner_decisions:table_column_policy",
        )
        if table_column_policy not in _VALID_TABLE_COLUMN_POLICIES:
            raise RuntimeError(
                f"{error_prefix}:planner_decisions:table_column_policy"
            )
        if unit_kind == "table":
            if table_column_policy in {
                "not_applicable_for_figure",
                "not_applicable_for_text",
            }:
                raise RuntimeError(
                    f"{error_prefix}:planner_decisions:table_column_policy"
                )
            table_columns = planner_decisions.get("table_columns", [])
            if table_columns not in (None, "") and not isinstance(table_columns, list):
                raise RuntimeError(f"{error_prefix}:planner_decisions:table_columns")
            if isinstance(table_columns, list):
                normalized_columns = _strict_string_list(
                    table_columns,
                    error_label=f"{error_prefix}:planner_decisions:table_columns",
                )
                if len(normalized_columns) != len(
                    table_columns
                ):
                    raise RuntimeError(
                        f"{error_prefix}:planner_decisions:table_columns"
                    )
            if visual_form_policy != "not_applicable_for_table":
                raise RuntimeError(
                    f"{error_prefix}:planner_decisions:visual_form_policy"
                )
        elif unit_kind in {"planned_figure", "figure"}:
            if table_column_policy != "not_applicable_for_figure":
                raise RuntimeError(
                    f"{error_prefix}:planner_decisions:table_column_policy"
                )
            if visual_form_policy in {
                "not_applicable_for_table",
                "not_applicable_for_text",
            }:
                raise RuntimeError(
                    f"{error_prefix}:planner_decisions:visual_form_policy"
                )
        else:
            if table_column_policy != "not_applicable_for_text":
                raise RuntimeError(
                    f"{error_prefix}:planner_decisions:table_column_policy"
                )
            if visual_form_policy != "not_applicable_for_text":
                raise RuntimeError(
                    f"{error_prefix}:planner_decisions:visual_form_policy"
                )
        label_compression_policy = _strict_string(
            planner_decisions.get("label_compression_policy"),
            error_label=f"{error_prefix}:planner_decisions:label_compression_policy",
        )
        if label_compression_policy not in _VALID_LABEL_COMPRESSION_POLICIES:
            raise RuntimeError(
                f"{error_prefix}:planner_decisions:label_compression_policy"
            )
        revision_hint_policy = _strict_string(
            planner_decisions.get("revision_hint_policy"),
            error_label=f"{error_prefix}:planner_decisions:revision_hint_policy",
        )
        if revision_hint_policy not in _VALID_REVISION_HINT_POLICIES:
            raise RuntimeError(
                f"{error_prefix}:planner_decisions:revision_hint_policy"
            )
        unit_ids_by_policy[placement_policy].append(unit_id)

    for policy_name, expected_ids in unit_ids_by_policy.items():
        if policy_lists[policy_name] != expected_ids:
            raise RuntimeError(f"{error_prefix}:{policy_name}")


def _placement_policy_for_unit(*, unit: dict[str, Any], gaps: list[str]) -> str:
    unit_id = _as_text(unit.get("artifact_unit_id", ""))
    if unit_id in {
        "text_goal_context",
        "table_evidence_snapshot",
        "planned_figure_metric_overview",
    }:
        return "must_keep_main_text"
    if unit_id == "text_evidence_gap_summary":
        return "appendix_allowed" if gaps else "drop_allowed"
    return "appendix_allowed"


def _planner_decision_contract_payload() -> dict[str, Any]:
    return {
        "schema_version": _ARTIFACT_PLANNER_DECISION_CONTRACT_VERSION,
        "decision_owner": "artifact_preparation_planner",
        "adapter_scope": "planning_decisions_only",
        "skill_owned_decisions": list(_SKILL_OWNED_ARTIFACT_DECISIONS),
        "fixed_code_derived_decision_fields": list(
            _FIXED_CODE_DERIVED_ARTIFACT_DECISIONS
        ),
        "fixed_code_owned_controls": list(_FIXED_CODE_ARTIFACT_CONTROLS),
        "allowed_policy_values": {
            "placement_policy": sorted(_VALID_PLACEMENT_POLICIES),
            "visual_form_policy": sorted(_VALID_VISUAL_FORM_POLICIES),
            "table_column_policy": sorted(_VALID_TABLE_COLUMN_POLICIES),
            "label_compression_policy": sorted(_VALID_LABEL_COMPRESSION_POLICIES),
            "revision_hint_policy": sorted(_VALID_REVISION_HINT_POLICIES),
        },
        "adapter_seam": "artifact_preparation_internal_planner_adapter",
        "transition_status": "adapter_output_required_or_explicit_compatibility_fallback",
        "removal_condition": (
            "Remove compatibility fallback after the artifact preparation planner "
            "adapter is wired for all supported runtime configurations."
        ),
    }


def _planner_table_columns_for_unit(unit: dict[str, Any]) -> list[str]:
    unit_id = _as_text(unit.get("artifact_unit_id", ""))
    if unit_id == "table_evidence_snapshot":
        return ["cohort", "baseline", "model", "delta"]
    if unit_id == "table_reproducibility_snapshot":
        return ["field", "value", "evidence"]
    return []


def _planner_visual_form_for_unit(unit: dict[str, Any]) -> str:
    unit_kind = _as_text(unit.get("unit_kind", ""))
    if unit_kind == "table":
        return "not_applicable_for_table"
    if unit_kind == "text":
        return "not_applicable_for_text"
    unit_id = _as_text(unit.get("artifact_unit_id", ""))
    if unit_id == "planned_figure_ablation_effects":
        return "horizontal_bar_delta"
    if unit_id == "planned_figure_stage_progress":
        return "line_trend"
    if unit_kind in {"planned_figure", "figure"}:
        return "paired_bar_delta"
    return "no_plot"


def _planner_decisions_for_unit(unit: dict[str, Any]) -> dict[str, Any]:
    unit_kind = _as_text(unit.get("unit_kind", ""))
    if unit_kind == "table":
        table_column_policy = "planner_selects_columns_from_evidence_payload"
    elif unit_kind in {"planned_figure", "figure"}:
        table_column_policy = "not_applicable_for_figure"
    else:
        table_column_policy = "not_applicable_for_text"
    return {
        "schema_version": _ARTIFACT_PLANNER_DECISION_SCHEMA_VERSION,
        "artifact_choice": unit_kind,
        "main_vs_appendix_placement": _as_text(unit.get("placement_policy", "")),
        "visual_form_policy": _planner_visual_form_for_unit(unit),
        "table_column_policy": table_column_policy,
        "table_columns": _planner_table_columns_for_unit(unit),
        "label_compression_policy": "planner_controls_human_readable_labels",
        "revision_hint_policy": "planner_records_revision_hints_for_review_retry",
    }


def _planning_policy_from_units(planning_units: list[dict[str, Any]]) -> dict[str, list[str]]:
    return {
        policy_name: [
            _as_text(unit.get("artifact_unit_id", ""))
            for unit in planning_units
            if _as_text(unit.get("placement_policy", "")) == policy_name
        ]
        for policy_name in _VALID_PLACEMENT_POLICIES
    }


def _artifact_planner_adapter_input_payload(
    *,
    paper_package_manifest: dict[str, Any],
    registry: dict[str, Any],
    claim_graph: dict[str, Any],
    governance_inputs: dict[str, Any],
    source_package_sha256: dict[str, str],
    candidate_planning_units: list[dict[str, Any]],
    gaps: list[str],
) -> dict[str, Any]:
    return {
        "schema_version": "paper_stage_v2_artifact_planner_adapter_input_v1",
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "adapter_seam": "artifact_preparation_internal_planner_adapter",
        "adapter_scope": "planning_decisions_only",
        "decision_contract": _planner_decision_contract_payload(),
        "fixed_code_role": list(_FIXED_CODE_ARTIFACT_CONTROLS),
        "fixed_code_derived_decision_fields": list(
            _FIXED_CODE_DERIVED_ARTIFACT_DECISIONS
        ),
        "planner_owned_decision_fields": list(_SKILL_OWNED_ARTIFACT_DECISIONS),
        "allowed_policy_values": {
            "placement_policy": sorted(_VALID_PLACEMENT_POLICIES),
            "visual_form_policy": sorted(_VALID_VISUAL_FORM_POLICIES),
            "table_column_policy": sorted(_VALID_TABLE_COLUMN_POLICIES),
            "label_compression_policy": sorted(_VALID_LABEL_COMPRESSION_POLICIES),
            "revision_hint_policy": sorted(_VALID_REVISION_HINT_POLICIES),
        },
        "experiment_id": _as_text(paper_package_manifest.get("experiment_id", "")),
        "source_package_sha256": dict(source_package_sha256),
        "candidate_planning_units": deepcopy(candidate_planning_units),
        "claim_graph": deepcopy(claim_graph),
        "evidence_registry": deepcopy(registry),
        "known_gaps": list(gaps),
        "core_artifact_labels": _as_dict(
            governance_inputs["paper_stage_policy"].get("core_artifact_labels", {})
        ),
        "waivable_rule_ids": _required_string_list(
            [
                _as_text(item)
                for item in _as_list(
                    governance_inputs["submission_readiness_contract"].get(
                        "waivable_rule_ids",
                        [],
                    )
                )
            ]
        ),
        "instructions": {
            "planner_must_decide": list(_SKILL_OWNED_ARTIFACT_DECISIONS),
            "planner_must_echo_fixed_code_derived_fields": {
                "artifact_choice": "copy the enclosing planning unit's unit_kind exactly",
                "main_vs_appendix_placement": (
                    "copy the enclosing planning unit's placement_policy exactly"
                ),
            },
            "fixed_code_must_validate": list(_FIXED_CODE_ARTIFACT_CONTROLS),
            "do_not_render_or_generate_assets": True,
            "do_not_call_image_or_plotting_apis": True,
            "rendering_and_api_calls_owned_by_fixed_pipeline": True,
            "do_not_invent_evidence_ids": True,
            "do_not_mark_review_passed": True,
        },
    }


def _candidate_planning_units_with_compatibility_decisions(
    *,
    candidate_planning_units: list[dict[str, Any]],
    gaps: list[str],
) -> list[dict[str, Any]]:
    planning_units = deepcopy(candidate_planning_units)
    for unit in planning_units:
        unit["placement_policy"] = _placement_policy_for_unit(unit=unit, gaps=gaps)
        unit["planner_decisions"] = _planner_decisions_for_unit(unit)
    return planning_units


def _compatibility_artifact_planner_adapter_output(
    *,
    adapter_input_payload: dict[str, Any],
    candidate_planning_units: list[dict[str, Any]],
    gaps: list[str],
) -> dict[str, Any]:
    planning_units = _candidate_planning_units_with_compatibility_decisions(
        candidate_planning_units=candidate_planning_units,
        gaps=gaps,
    )
    planning_policy = _planning_policy_from_units(planning_units)
    return {
        "schema_version": "paper_stage_v2_artifact_planner_adapter_output_v1",
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "adapter_seam": "artifact_preparation_internal_planner_adapter",
        "adapter_scope": "planning_decisions_only",
        "adapter_execution_mode": "compatibility_deterministic_fallback",
        "decision_owner": "artifact_preparation_planner_adapter",
        "compatibility_status": "temporary_compatibility_fallback",
        "removal_condition": (
            "Remove this deterministic compatibility fallback after the "
            "artifact preparation planner adapter is required in runtime."
        ),
        "adapter_input_sha256": _sha256_payload(adapter_input_payload),
        "planning_policy": planning_policy,
        "planning_units": planning_units,
        "fallback_source": {
            "source": "fixed_python_candidate_defaults",
            "status": "guarded_compatibility_path",
            "not_canonical_owner": True,
        },
    }


def _project_relative_artifact_planner_adapter_path(
    *,
    paths: dict[str, Path],
    path_key: str,
) -> str:
    return (
        str(
            Path(paths[path_key])
            .resolve()
            .relative_to(Path(paths["project_dir"]).resolve())
        )
        .replace("\\", "/")
    )


def _artifact_planner_adapter_prompt(
    *,
    paths: dict[str, Path],
    adapter_input_payload: dict[str, Any],
) -> str:
    candidate_units = [
        {
            "artifact_unit_id": _as_text(unit.get("artifact_unit_id", "")),
            "unit_kind": _as_text(unit.get("unit_kind", "")),
            "target_section": _as_text(unit.get("target_section", "")),
            "supported_visual_form_policies": _supported_visual_form_policies(unit),
            "claim_refs": _required_string_list(
                [_as_text(item) for item in _as_list(unit.get("claim_refs", []))]
            ),
            "evidence_refs": _required_string_list(
                [_as_text(item) for item in _as_list(unit.get("evidence_refs", []))]
            ),
        }
        for unit in _as_list(adapter_input_payload.get("candidate_planning_units", []))
        if isinstance(unit, dict)
    ]
    input_summary = {
        "schema_version": adapter_input_payload.get("schema_version", ""),
        "adapter_seam": adapter_input_payload.get("adapter_seam", ""),
        "adapter_scope": adapter_input_payload.get("adapter_scope", ""),
        "experiment_id": adapter_input_payload.get("experiment_id", ""),
        "adapter_input_json": _project_relative_artifact_planner_adapter_path(
            paths=paths,
            path_key="artifact_planner_adapter_input_path",
        ),
        "adapter_input_sha256": _sha256_payload(adapter_input_payload),
        "candidate_planning_unit_count": len(candidate_units),
        "candidate_planning_units": candidate_units,
        "known_gap_count": len(_as_list(adapter_input_payload.get("known_gaps", []))),
        "planner_owned_decision_fields": adapter_input_payload.get(
            "planner_owned_decision_fields", []
        ),
        "fixed_code_derived_decision_fields": adapter_input_payload.get(
            "fixed_code_derived_decision_fields", []
        ),
        "allowed_policy_values": adapter_input_payload.get("allowed_policy_values", {}),
        "instructions": adapter_input_payload.get("instructions", {}),
    }
    return (
        "You are the artifact_preparation internal planner adapter for an "
        "AI4S-generic paper pipeline.\n"
        "Return only JSON. Do not use markdown.\n"
        "Read the adapter input JSON from the path below before producing output. "
        "Use targeted reads of that file; do not enumerate directories or dump the "
        "whole input in your answer.\n"
        "Fixed code owns schema validation, evidence ID validation, file writing, "
        "renderer execution, hashes, and fail-closed gates.\n"
        "You own planning_units[*].placement_policy, visual form policy, table "
        "column policy, table columns, label compression policy, and revision "
        "hint policy.\n"
        "Fixed code derives artifact_choice from the planning unit's unit_kind; "
        "include planner_decisions.artifact_choice only as an exact echo of "
        "unit_kind, not as an artifact-type choice.\n"
        "planning_units[*].placement_policy is the only authoritative "
        "main-vs-appendix decision. Choose it only from must_keep_main_text, "
        "appendix_allowed, and drop_allowed. Fixed code derives "
        "planner_decisions.main_vs_appendix_placement from placement_policy; "
        "include it only as an exact echo of the same unit's placement_policy, "
        "never as main_text, appendix, drop, or another semantic alias.\n"
        "Your scope is planning_decisions_only. Do not render figures or tables, "
        "do not call image or plotting APIs, and do not write asset files. The fixed "
        "artifact_preparation rendering/API pipeline materializes assets after this "
        "adapter output is validated.\n"
        "Use only candidate planning units and evidence IDs present in the input. "
        "Do not invent domain-specific terminology unless it appears in evidence.\n"
        "Version fields are host-owned fixed metadata, not planner choices: "
        f'decision_contract.schema_version (top-level contract) is "{_ARTIFACT_PLANNER_DECISION_CONTRACT_VERSION}", '
        f'and planning_units[*].planner_decisions.schema_version must be "{_ARTIFACT_PLANNER_DECISION_SCHEMA_VERSION}". '
        "Do not copy the top-level contract version into a nested planner_decisions "
        "object.\n"
        "Output schema:\n"
        "{\n"
        '  "schema_version": "paper_stage_v2_artifact_planner_adapter_output_v1",\n'
        f'  "paper_stage_impl": "{PAPER_STAGE_V2_IMPL}",\n'
        '  "adapter_seam": "artifact_preparation_internal_planner_adapter",\n'
        '  "adapter_scope": "planning_decisions_only",\n'
        '  "adapter_execution_mode": "codex_skill_adapter_output",\n'
        '  "decision_owner": "artifact_preparation_planner_adapter",\n'
        '  "compatibility_status": "validated_codex_skill_adapter_output",\n'
        '  "adapter_input_sha256": "<provided below>",\n'
        '  "planning_policy": {"must_keep_main_text": [], "appendix_allowed": [], "drop_allowed": []},\n'
        '  "planning_units": [candidate units with placement_policy and planner_decisions]\n'
        "}\n"
        "Every planning unit must keep fixed fields unchanged: artifact_unit_id, "
        "unit_kind, target_section, claim_refs, evidence_refs, "
        "required_copied_artifacts, and plotting_instructions.\n"
        "For each planner_decisions object, include schema_version, artifact_choice, "
        "main_vs_appendix_placement, visual_form_policy, table_column_policy, table_columns, "
        "label_compression_policy, and revision_hint_policy.\n"
        "For each planner_decisions object, artifact_choice must exactly match the "
        "same planning unit's unit_kind value.\n"
        "For each planner_decisions object, main_vs_appendix_placement must exactly "
        "match the same planning unit's placement_policy value.\n"
        "For each planning unit, choose visual_form_policy only from that unit's "
        "supported_visual_form_policies list in the Adapter input summary. The global "
        "allowed_policy_values.visual_form_policy list is only the complete enum set.\n"
        "Adapter input summary:\n"
        + json.dumps(input_summary, ensure_ascii=False, indent=2, sort_keys=True)
    )


def _artifact_planner_adapter_runner_paths(
    *,
    paths: dict[str, Path],
    attempt_index: int,
) -> dict[str, Path]:
    planner_dir = Path(paths["planner_dir"])
    if attempt_index <= 1:
        return {
            "parsed_output_path": Path(paths["artifact_planner_adapter_parsed_output_path"]),
            "stdout_path": Path(paths["artifact_planner_adapter_stdout_path"]),
            "stderr_path": Path(paths["artifact_planner_adapter_stderr_path"]),
            "events_output_path": Path(paths["artifact_planner_adapter_events_path"]),
        }
    suffix = f"attempt{attempt_index}"
    return {
        "parsed_output_path": planner_dir / f"artifact_planner_adapter_{suffix}_parsed_output.json",
        "stdout_path": planner_dir / f"artifact_planner_adapter_{suffix}_stdout.txt",
        "stderr_path": planner_dir / f"artifact_planner_adapter_{suffix}_stderr.txt",
        "events_output_path": planner_dir / f"artifact_planner_adapter_{suffix}_events.jsonl",
    }


def _artifact_planner_adapter_attempt_record(
    *,
    attempt_index: int,
    max_attempts: int,
    runner_paths: dict[str, Path],
    runner_result: dict[str, Any],
    adapter_ok: bool,
    adapter_error: str,
) -> dict[str, Any]:
    from .codex_draft import (
        _codex_artifact_adapter_transient_backend_failure_allows_retry,
        _codex_artifact_adapter_transient_backend_retry_reason,
    )

    retry_reason = _codex_artifact_adapter_transient_backend_retry_reason(
        runner_result
    )
    transient_retryable = (
        _codex_artifact_adapter_transient_backend_failure_allows_retry(
            runner_result
        )
    )
    if (
        not retry_reason
        and _artifact_planner_adapter_transport_wrapper_allows_retry(
            runner_result=runner_result,
            adapter_error=adapter_error,
        )
    ):
        retry_reason = _as_text(adapter_error)
        transient_retryable = True
    return {
        "attempt_index": attempt_index,
        "max_attempts": max_attempts,
        "adapter_ok": bool(adapter_ok),
        "adapter_error": _as_text(adapter_error),
        "transient_backend_failure": bool(retry_reason),
        "retry_reason": retry_reason,
        "retryable_next_attempt": bool(
            transient_retryable and attempt_index < max_attempts
        ),
        "runner_artifacts": {
            key: str(value)
            for key, value in runner_paths.items()
        },
        "runner_result": runner_result,
    }


def _artifact_planner_adapter_blocked_status(
    *,
    paths: dict[str, Path],
    adapter_input_sha256: str,
    execution_source: str,
    execution_mode: str,
    invocation_result: dict[str, Any] | None = None,
    adapter_output_payload: dict[str, Any] | None = None,
    schema_validation_error: str = "",
    fixed_code_derived_decision_normalization: dict[str, Any] | None = None,
    ignored_preexisting_adapter_output: dict[str, Any] | None = None,
) -> dict[str, Any]:
    output_payload = _as_dict(adapter_output_payload or {})
    payload = {
        "schema_version": "paper_stage_v2_artifact_planner_adapter_status_v1",
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "adapter_seam": "artifact_preparation_internal_planner_adapter",
        "generated_at": utc_now_iso(),
        "adapter_execution_source": execution_source,
        "adapter_execution_mode": execution_mode,
        "adapter_scope": "planning_decisions_only",
        "adapter_input_path": str(paths["artifact_planner_adapter_input_path"]),
        "adapter_output_path": str(paths["artifact_planner_adapter_output_path"]),
        "adapter_input_sha256": adapter_input_sha256,
        "adapter_output_sha256": _sha256_payload(output_payload)
        if output_payload
        else "",
        "adapter_output_present": bool(output_payload),
        "compatibility_fallback_used": False,
        "compatibility_fallback_explicitly_allowed": False,
        "planner_adapter_invocation": dict(invocation_result or {}),
        "removal_condition": (
            "Provide artifact_planner_adapter_output.json from the "
            "artifact_preparation planner adapter, or explicitly allow the "
            "temporary deterministic compatibility fallback during migration."
        ),
    }
    normalization = _as_dict(fixed_code_derived_decision_normalization or {})
    if normalization:
        payload["fixed_code_derived_decision_normalization"] = normalization
    ignored_preexisting = _as_dict(ignored_preexisting_adapter_output or {})
    if ignored_preexisting:
        payload["ignored_preexisting_adapter_output"] = ignored_preexisting
    if schema_validation_error:
        payload["schema_validation_error"] = schema_validation_error
    return payload


def _artifact_planner_adapter_transport_wrapper_error(
    payload: dict[str, Any],
) -> str:
    if not payload:
        return ""
    if _as_text(payload.get("schema_version", "")) == (
        _ARTIFACT_PLANNER_ADAPTER_OUTPUT_SCHEMA_VERSION
    ):
        return ""
    payload_keys = set(payload)
    if _CODEX_COMMAND_EXECUTION_OUTPUT_KEYS.issubset(payload_keys):
        item_type = _as_text(payload.get("type", ""), default="unknown")
        return f"artifact_planner_adapter_transport_wrapper_output:{item_type}"
    item_payload = _as_dict(payload.get("item", {}))
    if (
        _as_text(payload.get("type", "")).startswith("item.")
        and _CODEX_COMMAND_EXECUTION_OUTPUT_KEYS.issubset(set(item_payload))
    ):
        item_type = _as_text(item_payload.get("type", ""), default="unknown")
        return f"artifact_planner_adapter_transport_wrapper_output:{item_type}"
    return ""


def _artifact_planner_adapter_transport_wrapper_allows_retry(
    *,
    runner_result: dict[str, Any],
    adapter_error: str,
) -> bool:
    if not _as_text(adapter_error).startswith(
        "artifact_planner_adapter_transport_wrapper_output:"
    ):
        return False
    return bool(runner_result.get("timed_out", False)) or (
        _as_text(runner_result.get("execution_status", "")) == "timeout"
    )


def _artifact_planner_adapter_invocation_backend_failure_reason(
    invocation_result: dict[str, Any],
) -> str:
    candidates = [
        _as_dict(invocation_result),
        _as_dict(invocation_result.get("docker_result", {})),
        _as_dict(_as_dict(invocation_result.get("docker_execution", {})).get("docker_result", {})),
    ]
    for candidate in candidates:
        reason = _as_text(candidate.get("backend_failure_reason", ""))
        if reason:
            return reason
    return ""


def _canonicalize_host_owned_artifact_planner_fields(
    payload: dict[str, Any],
    *,
    adapter_input_payload: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    normalized_payload = deepcopy(payload)
    normalized_fields: list[dict[str, Any]] = []
    candidate_units = {
        _as_text(unit.get("artifact_unit_id", "")): unit
        for unit in _as_list(
            adapter_input_payload.get("candidate_planning_units", [])
        )
        if isinstance(unit, dict) and _as_text(unit.get("artifact_unit_id", ""))
    }
    planning_units = normalized_payload.get("planning_units", [])
    if not isinstance(planning_units, list):
        planning_units = []
    for index, unit in enumerate(planning_units):
        if not isinstance(unit, dict):
            continue
        unit_id = _as_text(unit.get("artifact_unit_id", ""))
        candidate_unit = _as_dict(candidate_units.get(unit_id, {}))
        if candidate_unit:
            for fixed_key in _HOST_OWNED_ARTIFACT_PLANNING_UNIT_FIELDS:
                original_value = deepcopy(unit.get(fixed_key))
                canonical_value = deepcopy(candidate_unit.get(fixed_key))
                if original_value == canonical_value:
                    continue
                unit[fixed_key] = canonical_value
                normalized_fields.append(
                    {
                        "planning_unit_index": index,
                        "artifact_unit_id": unit_id,
                        "field": fixed_key,
                        "original_value": original_value,
                        "normalized_value": canonical_value,
                        "reason": "host_owned_candidate_unit_field",
                    }
                )
        unit_kind = _as_text(unit.get("unit_kind", ""))
        if not unit_kind:
            continue
        planner_decisions = unit.get("planner_decisions", {})
        if not isinstance(planner_decisions, dict) or not planner_decisions:
            continue
        original_schema_version = _as_text(
            planner_decisions.get("schema_version", "")
        )
        if original_schema_version != _ARTIFACT_PLANNER_DECISION_SCHEMA_VERSION:
            planner_decisions["schema_version"] = (
                _ARTIFACT_PLANNER_DECISION_SCHEMA_VERSION
            )
            normalized_fields.append(
                {
                    "planning_unit_index": index,
                    "artifact_unit_id": unit_id,
                    "field": "planner_decisions.schema_version",
                    "original_value": original_schema_version,
                    "normalized_value": (
                        _ARTIFACT_PLANNER_DECISION_SCHEMA_VERSION
                    ),
                    "reason": "host_owned_schema_marker",
                }
            )
        original_artifact_choice = _as_text(
            planner_decisions.get("artifact_choice", "")
        )
        if original_artifact_choice != unit_kind:
            planner_decisions["artifact_choice"] = unit_kind
            normalized_fields.append(
                {
                    "planning_unit_index": index,
                    "artifact_unit_id": unit_id,
                    "field": "planner_decisions.artifact_choice",
                    "original_value": original_artifact_choice,
                    "normalized_value": unit_kind,
                    "reason": "fixed_code_derived_from_unit_kind",
                }
            )
        placement_policy = _as_text(unit.get("placement_policy", ""))
        original_main_vs_appendix_placement = _as_text(
            planner_decisions.get("main_vs_appendix_placement", "")
        )
        if (
            placement_policy
            and original_main_vs_appendix_placement != placement_policy
        ):
            planner_decisions["main_vs_appendix_placement"] = placement_policy
            normalized_fields.append(
                {
                    "planning_unit_index": index,
                    "artifact_unit_id": unit_id,
                    "field": "planner_decisions.main_vs_appendix_placement",
                    "original_value": original_main_vs_appendix_placement,
                    "normalized_value": placement_policy,
                    "reason": "fixed_code_derived_from_placement_policy",
                }
            )
        unit["planner_decisions"] = planner_decisions
    normalization_record = {
        "schema_version": (
            "paper_stage_v2_fixed_code_derived_decision_normalization_v1"
        ),
        "policy": (
            "host_owned_candidate_and_fixed_code_derived_planner_fields_are_"
            "canonicalized"
        ),
        "applied": bool(normalized_fields),
        "normalized_field_count": len(normalized_fields),
        "normalized_fields": normalized_fields,
    }
    return normalized_payload, normalization_record


def _invoke_artifact_planner_adapter(
    *,
    paths: dict[str, Path],
    adapter_input_payload: dict[str, Any],
) -> dict[str, Any]:
    from .codex_draft import _ensure_runner_completed, _run_codex_exec

    prompt_text = _artifact_planner_adapter_prompt(
        paths=paths,
        adapter_input_payload=adapter_input_payload,
    )
    atomic_write_text(
        paths["artifact_planner_adapter_prompt_path"],
        prompt_text,
        encoding="utf-8",
    )
    adapter_input_sha256 = _sha256_payload(adapter_input_payload)
    try:
        adapter_schema_payload = load_json_schema(
            ARTIFACT_PLANNER_ADAPTER_OUTPUT_SCHEMA_PATH
        )
    except Exception as exc:
        status_payload = _artifact_planner_adapter_blocked_status(
            paths=paths,
            adapter_input_sha256=adapter_input_sha256,
            execution_source="blocked_invalid_output_schema",
            execution_mode="invalid_output_schema",
            schema_validation_error=str(exc).strip(),
        )
        atomic_write_json(
            paths["artifact_planner_adapter_status_path"],
            status_payload,
            ensure_ascii=False,
            indent=2,
        )
        raise RuntimeError("artifact_planner_adapter_output_schema_invalid") from exc
    atomic_write_json(
        paths["artifact_planner_adapter_schema_path"],
        adapter_schema_payload,
        ensure_ascii=False,
        indent=2,
    )
    max_attempts = max(1, int(ARTIFACT_PLANNER_ADAPTER_RETRY_MAX_ATTEMPTS))
    adapter_output_path = Path(paths["artifact_planner_adapter_output_path"])
    adapter_result: dict[str, Any] = {}
    attempt_records: list[dict[str, Any]] = []
    adapter_ok = False
    adapter_error = ""
    adapter_output: dict[str, Any] = {}
    for attempt_index in range(1, max_attempts + 1):
        runner_paths = _artifact_planner_adapter_runner_paths(
            paths=paths,
            attempt_index=attempt_index,
        )
        for output_path in (
            adapter_output_path,
            runner_paths["parsed_output_path"],
        ):
            try:
                output_path.unlink()
            except FileNotFoundError:
                pass
        adapter_result = _run_codex_exec(
            role="artifact_planner_adapter",
            prompt_text=prompt_text,
            working_dir=Path(paths["project_dir"]),
            output_schema_path=Path(paths["artifact_planner_adapter_schema_path"]),
            final_output_path=adapter_output_path,
            parsed_output_path=runner_paths["parsed_output_path"],
            stdout_path=runner_paths["stdout_path"],
            stderr_path=runner_paths["stderr_path"],
            events_output_path=runner_paths["events_output_path"],
        )
        adapter_ok, adapter_error = _ensure_runner_completed(
            adapter_result,
            label="artifact_planner_adapter",
        )
        adapter_output = _read_json(adapter_output_path)
        transport_wrapper_error = _artifact_planner_adapter_transport_wrapper_error(
            adapter_output
        )
        if transport_wrapper_error:
            adapter_ok = False
            adapter_error = transport_wrapper_error
            adapter_output = {}
            adapter_result = dict(adapter_result)
            adapter_result["schema_valid"] = False
            adapter_result["validation_error"] = transport_wrapper_error
            adapter_result["business_output_present"] = False
            adapter_result["transport_wrapper_output_present"] = True
        if not adapter_output:
            adapter_ok = False
            adapter_error = adapter_error or "artifact_planner_adapter_output_missing"
        attempt_record = _artifact_planner_adapter_attempt_record(
            attempt_index=attempt_index,
            max_attempts=max_attempts,
            runner_paths=runner_paths,
            runner_result=adapter_result,
            adapter_ok=adapter_ok,
            adapter_error=adapter_error,
        )
        attempt_records.append(attempt_record)
        if adapter_ok or not attempt_record["retryable_next_attempt"]:
            break

    adapter_invocation = dict(adapter_result)
    adapter_invocation["adapter_retry_attempts"] = attempt_records
    adapter_invocation["adapter_retry_attempt_count"] = len(attempt_records)
    adapter_invocation["adapter_retry_max_attempts"] = max_attempts
    adapter_invocation["adapter_selected_attempt_index"] = (
        int(attempt_records[-1].get("attempt_index", 0) or 0)
        if attempt_records
        else 0
    )
    adapter_invocation["adapter_retry_exhausted"] = bool(
        not adapter_ok
        and len(attempt_records) >= max_attempts
        and bool(attempt_records[-1].get("transient_backend_failure", False))
        if attempt_records
        else False
    )

    if not adapter_ok or not adapter_output:
        return {
            "adapter_output": {},
            "invocation_result": adapter_invocation,
        }
    return {
        "adapter_output": adapter_output,
        "invocation_result": adapter_invocation,
    }


def _validate_artifact_planner_adapter_output(
    *,
    payload: dict[str, Any],
    adapter_input_payload: dict[str, Any],
    error_prefix: str,
) -> None:
    adapter_execution_mode = _as_text(payload.get("adapter_execution_mode", ""))
    allowed_top_level_keys = set(_ARTIFACT_PLANNER_ADAPTER_TOP_LEVEL_KEYS)
    if adapter_execution_mode != "compatibility_deterministic_fallback":
        allowed_top_level_keys.discard("removal_condition")
        allowed_top_level_keys.discard("fallback_source")
    unexpected_payload_keys = _unexpected_keys(payload, allowed_top_level_keys)
    if unexpected_payload_keys:
        raise RuntimeError(
            f"{error_prefix}:unexpected_keys:" + ",".join(unexpected_payload_keys)
        )
    if _as_text(payload.get("schema_version", "")) != (
        _ARTIFACT_PLANNER_ADAPTER_OUTPUT_SCHEMA_VERSION
    ):
        raise RuntimeError(f"{error_prefix}:schema_version")
    if _as_text(payload.get("adapter_seam", "")) != (
        "artifact_preparation_internal_planner_adapter"
    ):
        raise RuntimeError(f"{error_prefix}:adapter_seam")
    if _as_text(payload.get("adapter_scope", "")) != "planning_decisions_only":
        raise RuntimeError(f"{error_prefix}:adapter_scope")
    if adapter_execution_mode not in {
        "codex_skill_adapter_output",
        "compatibility_deterministic_fallback",
    }:
        raise RuntimeError(f"{error_prefix}:adapter_execution_mode")
    if _as_text(payload.get("decision_owner", "")) != (
        "artifact_preparation_planner_adapter"
    ):
        raise RuntimeError(f"{error_prefix}:decision_owner")
    if _as_text(payload.get("adapter_input_sha256", "")) != _sha256_payload(
        adapter_input_payload
    ):
        raise RuntimeError(f"{error_prefix}:adapter_input_sha256")
    if adapter_execution_mode == "compatibility_deterministic_fallback":
        if _as_text(payload.get("compatibility_status", "")) != (
            "temporary_compatibility_fallback"
        ):
            raise RuntimeError(f"{error_prefix}:compatibility_status")
        if not _as_text(payload.get("removal_condition", "")):
            raise RuntimeError(f"{error_prefix}:removal_condition")
        fallback_source = _as_dict(payload.get("fallback_source", {}))
        if _as_text(fallback_source.get("source", "")) != (
            "fixed_python_candidate_defaults"
        ):
            raise RuntimeError(f"{error_prefix}:fallback_source")
        if not bool(fallback_source.get("not_canonical_owner", False)):
            raise RuntimeError(f"{error_prefix}:fallback_source:not_canonical_owner")
    planning_policy = _as_dict(payload.get("planning_policy", {}))
    if set(planning_policy.keys()) != set(_VALID_PLACEMENT_POLICIES):
        raise RuntimeError(f"{error_prefix}:planning_policy")
    planning_units = _as_list(payload.get("planning_units", []))
    if not planning_units:
        raise RuntimeError(f"{error_prefix}:planning_units")
    candidate_units = {
        _as_text(unit.get("artifact_unit_id", "")): unit
        for unit in _as_list(adapter_input_payload.get("candidate_planning_units", []))
        if isinstance(unit, dict) and _as_text(unit.get("artifact_unit_id", ""))
    }
    seen_unit_ids: set[str] = set()
    unit_ids_by_policy: dict[str, list[str]] = {name: [] for name in _VALID_PLACEMENT_POLICIES}
    for index, unit in enumerate(planning_units):
        if not isinstance(unit, dict):
            raise RuntimeError(f"{error_prefix}:planning_units[{index}]")
        unexpected_unit_keys = _unexpected_keys(unit, _ARTIFACT_PLANNING_UNIT_KEYS)
        if unexpected_unit_keys:
            raise RuntimeError(
                f"{error_prefix}:planning_units[{index}]:unexpected_keys:"
                + ",".join(unexpected_unit_keys)
            )
        unit_id = _as_text(unit.get("artifact_unit_id", ""))
        if not unit_id:
            raise RuntimeError(f"{error_prefix}:artifact_unit_id")
        if unit_id in seen_unit_ids:
            raise RuntimeError(f"{error_prefix}:duplicate_artifact_unit_id")
        seen_unit_ids.add(unit_id)
        candidate_unit = _as_dict(candidate_units.get(unit_id, {}))
        if not candidate_unit:
            raise RuntimeError(f"{error_prefix}:unknown_candidate_unit:{unit_id}")
        for fixed_key in _HOST_OWNED_ARTIFACT_PLANNING_UNIT_FIELDS:
            if unit.get(fixed_key) != candidate_unit.get(fixed_key):
                raise RuntimeError(f"{error_prefix}:candidate_unit_drift:{unit_id}:{fixed_key}")
        placement_policy = _as_text(unit.get("placement_policy", ""))
        if placement_policy not in _VALID_PLACEMENT_POLICIES:
            raise RuntimeError(f"{error_prefix}:placement_policy")
        planner_decisions = _as_dict(unit.get("planner_decisions", {}))
        if not planner_decisions:
            raise RuntimeError(f"{error_prefix}:planner_decisions")
        unexpected_decision_keys = _unexpected_keys(
            planner_decisions,
            _ARTIFACT_PLANNER_DECISION_KEYS,
        )
        if unexpected_decision_keys:
            raise RuntimeError(
                f"{error_prefix}:planning_units[{index}]:planner_decisions:"
                "unexpected_keys:"
                + ",".join(unexpected_decision_keys)
            )
        if _as_text(planner_decisions.get("schema_version", "")) != (
            _ARTIFACT_PLANNER_DECISION_SCHEMA_VERSION
        ):
            raise RuntimeError(f"{error_prefix}:planner_decisions:schema_version")
        if _as_text(planner_decisions.get("artifact_choice", "")) != _as_text(
            unit.get("unit_kind", "")
        ):
            raise RuntimeError(f"{error_prefix}:planner_decisions:artifact_choice")
        if _as_text(
            planner_decisions.get("main_vs_appendix_placement", "")
        ) != placement_policy:
            raise RuntimeError(
                f"{error_prefix}:planner_decisions:main_vs_appendix_placement"
            )
        table_column_policy = _as_text(
            planner_decisions.get("table_column_policy", "")
        )
        if table_column_policy not in _VALID_TABLE_COLUMN_POLICIES:
            raise RuntimeError(
                f"{error_prefix}:planner_decisions:table_column_policy"
            )
        unit_kind = _as_text(unit.get("unit_kind", ""))
        visual_form_policy = _as_text(
            planner_decisions.get("visual_form_policy", "")
        )
        if visual_form_policy not in _VALID_VISUAL_FORM_POLICIES:
            raise RuntimeError(
                f"{error_prefix}:planner_decisions:visual_form_policy"
            )
        if visual_form_policy not in _supported_visual_form_policies(candidate_unit):
            raise RuntimeError(
                f"{error_prefix}:planner_decisions:visual_form_policy"
            )
        table_columns = planner_decisions.get("table_columns", [])
        if unit_kind == "table":
            if table_column_policy in {
                "not_applicable_for_figure",
                "not_applicable_for_text",
            }:
                raise RuntimeError(
                    f"{error_prefix}:planner_decisions:table_column_policy"
                )
            if not isinstance(table_columns, list):
                raise RuntimeError(f"{error_prefix}:planner_decisions:table_columns")
            normalized_columns = _required_string_list(
                [_as_text(item) for item in table_columns]
            )
            if not normalized_columns or len(normalized_columns) != len(table_columns):
                raise RuntimeError(f"{error_prefix}:planner_decisions:table_columns")
            if visual_form_policy != "not_applicable_for_table":
                raise RuntimeError(
                    f"{error_prefix}:planner_decisions:visual_form_policy"
                )
        elif unit_kind in {"planned_figure", "figure"}:
            if table_column_policy != "not_applicable_for_figure":
                raise RuntimeError(
                    f"{error_prefix}:planner_decisions:table_column_policy"
                )
            if table_columns not in (None, "", []):
                raise RuntimeError(f"{error_prefix}:planner_decisions:table_columns")
            if visual_form_policy in {
                "not_applicable_for_table",
                "not_applicable_for_text",
            }:
                raise RuntimeError(
                    f"{error_prefix}:planner_decisions:visual_form_policy"
                )
        else:
            if table_column_policy != "not_applicable_for_text":
                raise RuntimeError(
                    f"{error_prefix}:planner_decisions:table_column_policy"
                )
            if table_columns not in (None, "", []):
                raise RuntimeError(f"{error_prefix}:planner_decisions:table_columns")
            if visual_form_policy != "not_applicable_for_text":
                raise RuntimeError(
                    f"{error_prefix}:planner_decisions:visual_form_policy"
                )
        if (
            _as_text(planner_decisions.get("label_compression_policy", ""))
            not in _VALID_LABEL_COMPRESSION_POLICIES
        ):
            raise RuntimeError(
                f"{error_prefix}:planner_decisions:label_compression_policy"
            )
        if (
            _as_text(planner_decisions.get("revision_hint_policy", ""))
            not in _VALID_REVISION_HINT_POLICIES
        ):
            raise RuntimeError(
                f"{error_prefix}:planner_decisions:revision_hint_policy"
            )
        unit_ids_by_policy[placement_policy].append(unit_id)
    for policy_name, expected_ids in unit_ids_by_policy.items():
        if _as_list(planning_policy.get(policy_name, [])) != expected_ids:
            raise RuntimeError(f"{error_prefix}:planning_policy:{policy_name}")


def _materialize_artifact_planner_adapter_output(
    *,
    paths: dict[str, Path],
    adapter_input_payload: dict[str, Any],
    candidate_planning_units: list[dict[str, Any]],
    gaps: list[str],
    allow_compatibility_fallback: bool = False,
) -> dict[str, Any]:
    adapter_output_path = Path(paths["artifact_planner_adapter_output_path"])
    adapter_input_sha256 = _sha256_payload(adapter_input_payload)
    existing_output = _read_json(adapter_output_path)
    ignored_preexisting_adapter_output: dict[str, Any] = {}
    if existing_output:
        existing_input_sha256 = _as_text(existing_output.get("adapter_input_sha256", ""))
        if existing_input_sha256 != adapter_input_sha256:
            ignored_preexisting_adapter_output = {
                "present": True,
                "reason": "adapter_input_sha256_mismatch",
                "expected_adapter_input_sha256": adapter_input_sha256,
                "actual_adapter_input_sha256": existing_input_sha256,
                "preexisting_adapter_output_sha256": _sha256_payload(existing_output),
            }
            existing_output = {}
    if existing_output:
        adapter_output_payload = existing_output
        adapter_execution_source = "preexisting_adapter_output"
    else:
        if allow_compatibility_fallback:
            adapter_output_payload = _compatibility_artifact_planner_adapter_output(
                adapter_input_payload=adapter_input_payload,
                candidate_planning_units=candidate_planning_units,
                gaps=gaps,
            )
            adapter_execution_source = "generated_explicit_compatibility_fallback"
            invocation_result = {}
        else:
            adapter_result = _invoke_artifact_planner_adapter(
                paths=paths,
                adapter_input_payload=adapter_input_payload,
            )
            adapter_output_payload = _as_dict(adapter_result.get("adapter_output", {}))
            invocation_result = _as_dict(adapter_result.get("invocation_result", {}))
            adapter_execution_source = "generated_planner_adapter_output"
            if not adapter_output_payload:
                if bool(invocation_result.get("adapter_retry_exhausted", False)):
                    adapter_output_payload = _compatibility_artifact_planner_adapter_output(
                        adapter_input_payload=adapter_input_payload,
                        candidate_planning_units=candidate_planning_units,
                        gaps=gaps,
                    )
                    adapter_execution_source = (
                        "generated_backend_exhausted_compatibility_fallback"
                    )
                else:
                    invocation_failure_reason = (
                        _artifact_planner_adapter_invocation_backend_failure_reason(
                            invocation_result
                        )
                    )
                    status_payload = _artifact_planner_adapter_blocked_status(
                        paths=paths,
                        adapter_input_sha256=adapter_input_sha256,
                        execution_source="blocked_missing_adapter_output",
                        execution_mode="missing_required_adapter_output",
                        invocation_result=invocation_result,
                        ignored_preexisting_adapter_output=(
                            ignored_preexisting_adapter_output
                        ),
                    )
                    atomic_write_json(
                        paths["artifact_planner_adapter_status_path"],
                        status_payload,
                        ensure_ascii=False,
                        indent=2,
                    )
                    if invocation_failure_reason:
                        raise RuntimeError(
                            "artifact_planner_adapter_invocation_failed:"
                            f"{invocation_failure_reason}"
                        )
                    raise RuntimeError(
                        "artifact_planner_adapter_output_missing:"
                        "adapter_output_required_or_explicit_compatibility_fallback"
                    )
        atomic_write_json(
            adapter_output_path,
            adapter_output_payload,
            ensure_ascii=False,
            indent=2,
        )
    if existing_output:
        invocation_result = {}
    fixed_code_derived_decision_normalization: dict[str, Any] = {}
    if adapter_output_payload:
        (
            adapter_output_payload,
            fixed_code_derived_decision_normalization,
        ) = _canonicalize_host_owned_artifact_planner_fields(
            adapter_output_payload,
            adapter_input_payload=adapter_input_payload,
        )
        if fixed_code_derived_decision_normalization.get("applied"):
            atomic_write_json(
                adapter_output_path,
                adapter_output_payload,
                ensure_ascii=False,
                indent=2,
            )
    adapter_execution_mode = _as_text(
        adapter_output_payload.get("adapter_execution_mode", "")
    )
    if (
        adapter_execution_mode == "compatibility_deterministic_fallback"
        and not allow_compatibility_fallback
        and adapter_execution_source
        != "generated_backend_exhausted_compatibility_fallback"
    ):
        status_payload = {
            "schema_version": "paper_stage_v2_artifact_planner_adapter_status_v1",
            "paper_stage_impl": PAPER_STAGE_V2_IMPL,
            "adapter_seam": "artifact_preparation_internal_planner_adapter",
            "generated_at": utc_now_iso(),
            "adapter_execution_source": (
                "blocked_preexisting_compatibility_fallback"
                if existing_output
                else "blocked_generated_compatibility_fallback"
            ),
            "adapter_execution_mode": adapter_execution_mode,
            "adapter_scope": "planning_decisions_only",
            "adapter_input_path": str(paths["artifact_planner_adapter_input_path"]),
            "adapter_output_path": str(paths["artifact_planner_adapter_output_path"]),
            "adapter_input_sha256": adapter_input_sha256,
            "adapter_output_sha256": _sha256_payload(adapter_output_payload),
            "compatibility_fallback_used": True,
            "compatibility_fallback_explicitly_allowed": False,
            "removal_condition": _as_text(
                adapter_output_payload.get("removal_condition", "")
            ),
        }
        if ignored_preexisting_adapter_output:
            status_payload["ignored_preexisting_adapter_output"] = (
                ignored_preexisting_adapter_output
            )
        atomic_write_json(
            paths["artifact_planner_adapter_status_path"],
            status_payload,
            ensure_ascii=False,
            indent=2,
        )
        raise RuntimeError(
            "artifact_planner_adapter_output_invalid:"
            "compatibility_fallback_requires_explicit_allowance"
        )
    try:
        _validate_artifact_planner_adapter_output(
            payload=adapter_output_payload,
            adapter_input_payload=adapter_input_payload,
            error_prefix="artifact_planner_adapter_output_invalid",
        )
    except RuntimeError as exc:
        status_payload = _artifact_planner_adapter_blocked_status(
            paths=paths,
            adapter_input_sha256=adapter_input_sha256,
            execution_source="blocked_invalid_adapter_output"
            if not existing_output
            else "blocked_invalid_preexisting_adapter_output",
            execution_mode=adapter_execution_mode or "invalid_adapter_output",
            invocation_result=invocation_result,
            adapter_output_payload=adapter_output_payload,
            schema_validation_error=str(exc).strip(),
            fixed_code_derived_decision_normalization=(
                fixed_code_derived_decision_normalization
            ),
            ignored_preexisting_adapter_output=ignored_preexisting_adapter_output,
        )
        atomic_write_json(
            paths["artifact_planner_adapter_status_path"],
            status_payload,
            ensure_ascii=False,
            indent=2,
        )
        raise
    status_payload = {
        "schema_version": "paper_stage_v2_artifact_planner_adapter_status_v1",
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "adapter_seam": "artifact_preparation_internal_planner_adapter",
        "generated_at": utc_now_iso(),
        "adapter_execution_source": adapter_execution_source,
        "adapter_execution_mode": adapter_execution_mode,
        "adapter_scope": "planning_decisions_only",
        "adapter_input_path": str(paths["artifact_planner_adapter_input_path"]),
        "adapter_output_path": str(paths["artifact_planner_adapter_output_path"]),
        "adapter_input_sha256": adapter_input_sha256,
        "adapter_output_sha256": _sha256_payload(adapter_output_payload),
        "compatibility_fallback_used": (
            adapter_execution_mode == "compatibility_deterministic_fallback"
        ),
        "compatibility_fallback_explicitly_allowed": bool(
            allow_compatibility_fallback
        )
        or adapter_execution_source
        == "generated_backend_exhausted_compatibility_fallback",
        "planner_adapter_invocation": invocation_result,
        "fixed_code_derived_decision_normalization": (
            fixed_code_derived_decision_normalization
        ),
        "ignored_preexisting_adapter_output": ignored_preexisting_adapter_output,
        "removal_condition": _as_text(adapter_output_payload.get("removal_condition", "")),
    }
    atomic_write_json(
        paths["artifact_planner_adapter_status_path"],
        status_payload,
        ensure_ascii=False,
        indent=2,
    )
    return {
        "adapter_output": adapter_output_payload,
        "status": status_payload,
    }


def _validate_plotting_payloads_for_artifact_preparation(
    *,
    paths: dict[str, Path],
    artifact_plan_payload: dict[str, Any],
    invalid_error_prefix: str,
) -> dict[str, dict[str, Any]]:
    paper_figure_data_payload = _read_json(Path(paths["paper_figure_data_path"]))
    if _as_text(paper_figure_data_payload.get("schema_version", "")) != (
        "scientific_plotting_figure_bundle_v1"
    ):
        raise RuntimeError(f"{invalid_error_prefix}:paper_figure_data_json:schema_version")
    if _as_text(paper_figure_data_payload.get("artifact_plan_schema_version", "")) != (
        PAPER_PACKAGE_ARTIFACT_PLAN_SCHEMA_VERSION
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:paper_figure_data_json:artifact_plan_schema_version"
        )
    if _as_text(paper_figure_data_payload.get("artifact_plan_sha256", "")) != _sha256_payload(
        artifact_plan_payload
    ):
        raise RuntimeError(f"{invalid_error_prefix}:paper_figure_data_json:artifact_plan_sha256")

    figure_manifest_payload = _read_json(Path(paths["figure_manifest_path"]))
    if not figure_manifest_payload:
        raise RuntimeError(f"{invalid_error_prefix}:figure_manifest_json")
    figure_review_payload = _read_json(Path(paths["figure_review_path"]))
    if not figure_review_payload:
        raise RuntimeError(f"{invalid_error_prefix}:figure_review_json")

    artifact_visual_qa_payload = _read_json(Path(paths["artifact_visual_qa_path"]))
    if _as_text(artifact_visual_qa_payload.get("schema_version", "")) != (
        PAPER_STAGE_V2_ARTIFACT_VISUAL_QA_SCHEMA_VERSION
    ):
        raise RuntimeError(f"{invalid_error_prefix}:artifact_visual_qa_json:schema_version")
    if _as_text(artifact_visual_qa_payload.get("subflow_id", "")) != (
        "artifact_preparation"
    ):
        raise RuntimeError(f"{invalid_error_prefix}:artifact_visual_qa_json:subflow_id")
    if _as_text(
        artifact_visual_qa_payload.get("canonical_owner_subflow_id", "")
    ) != "artifact_preparation":
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_visual_qa_json:"
            "canonical_owner_subflow_id"
        )
    if _as_text(
        artifact_visual_qa_payload.get("canonical_internal_step_id", "")
    ) != "artifact_preparation_review_advisory":
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_visual_qa_json:"
            "canonical_internal_step_id"
        )
    if _as_text(
        artifact_visual_qa_payload.get("compatibility_source_subflow_id", "")
    ) != "artifact_plan_local_plotting":
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_visual_qa_json:"
            "compatibility_source_subflow_id"
        )
    if _as_list(artifact_visual_qa_payload.get("missing_review_ids", [])):
        raise RuntimeError(f"{invalid_error_prefix}:artifact_visual_qa_json:missing_review_ids")
    if _as_list(artifact_visual_qa_payload.get("qa_gate_blocking_ids", [])):
        raise RuntimeError(f"{invalid_error_prefix}:artifact_visual_qa_json:qa_gate_blocking_ids")
    visual_artifacts = [
        dict(item)
        for item in _as_list(artifact_visual_qa_payload.get("visual_artifacts", []))
        if isinstance(item, dict)
    ]
    if not visual_artifacts:
        raise RuntimeError(f"{invalid_error_prefix}:artifact_visual_qa_json:visual_artifacts")
    project_root = Path(paths["project_dir"]).resolve()
    for artifact in visual_artifacts:
        if not bool(artifact.get("approved", False)):
            continue
        artifact_id = _as_text(artifact.get("artifact_id", ""))
        asset_paths = _as_dict(artifact.get("asset_paths", {}))
        for asset_key in (
            "canonical_asset_path",
            "data_asset_path",
            "preview_asset_path",
            "editable_sidecar_path",
        ):
            asset_path = _as_text(artifact.get(asset_key, ""))
            if not asset_path:
                continue
            if asset_path not in {_as_text(path_text) for path_text in asset_paths.values()}:
                raise RuntimeError(
                    f"{invalid_error_prefix}:artifact_visual_qa_json:semantic_asset_not_declared:{artifact_id}:{asset_key}"
                )
            resolved_path = (project_root / asset_path).resolve()
            if project_root not in (resolved_path, *resolved_path.parents):
                raise RuntimeError(
                    f"{invalid_error_prefix}:artifact_visual_qa_json:semantic_asset_outside_project:{artifact_id}:{asset_key}"
                )
            if not resolved_path.is_file():
                raise RuntimeError(
                    f"{invalid_error_prefix}:artifact_visual_qa_json:semantic_asset_missing:{artifact_id}:{asset_key}"
                )

    figure_cards_manifest_payload = _read_json(Path(paths["figure_cards_manifest_path"]))
    if _as_text(figure_cards_manifest_payload.get("schema_version", "")) != (
        "paper_figure_cards_manifest_v1"
    ):
        raise RuntimeError(f"{invalid_error_prefix}:figure_cards_manifest_json:schema_version")
    if not _as_list(figure_cards_manifest_payload.get("figure_cards", [])):
        raise RuntimeError(f"{invalid_error_prefix}:figure_cards_manifest_json:figure_cards")
    return {
        "paper_figure_data": paper_figure_data_payload,
        "figure_manifest": figure_manifest_payload,
        "figure_review": figure_review_payload,
        "artifact_visual_qa": artifact_visual_qa_payload,
        "figure_cards_manifest": figure_cards_manifest_payload,
    }


def build_artifact_preparation_bundle_payload(
    *,
    paths: dict[str, Path],
    artifact_planning_output_files: list[str],
    plotting_output_files: list[str],
) -> dict[str, Any]:
    artifact_planning_bundle_path = Path(paths["artifact_planning_bundle_path"])
    plot_bundle_path = Path(paths["plot_bundle_path"])
    artifact_planning_bundle_status = _compatibility_bundle_status(
        artifact_planning_bundle_path
    )
    plot_bundle_status = _compatibility_bundle_status(plot_bundle_path)

    artifact_plan_payload = _read_json(Path(paths["artifact_plan_path"]))
    artifact_plan_mirror_payload = _read_json(Path(paths["paper_package_artifact_plan_path"]))
    adapter_input_payload = _read_json(Path(paths["artifact_planner_adapter_input_path"]))
    adapter_output_payload = _read_json(Path(paths["artifact_planner_adapter_output_path"]))
    adapter_status_payload = _read_json(Path(paths["artifact_planner_adapter_status_path"]))
    governance_bundle_payload = load_and_validate_governance_bundle(
        paths=paths,
        bundle_path=Path(paths["governance_bundle_path"]),
        missing_error_prefix="artifact_preparation_missing_or_invalid_input",
        invalid_error_prefix="artifact_preparation_governance_bundle_invalid",
    )
    evidence_bundle_payload = load_and_validate_evidence_packaging_bundle(
        paths=paths,
        bundle_path=Path(paths["evidence_packaging_bundle_path"]),
        missing_error_prefix="artifact_preparation_missing_or_invalid_input",
        invalid_error_prefix="artifact_preparation_evidence_bundle_invalid",
    )
    source_package_sha256 = _package_source_sha256(paths)
    compatibility_artifact_plan_status = _compatibility_artifact_plan_status(paths)
    validate_artifact_plan_payload(
        artifact_plan_payload,
        error_prefix="artifact_preparation_artifact_plan_invalid:artifact_plan_json",
    )
    artifact_plan_sha256 = _sha256_payload(artifact_plan_payload)
    artifact_plan_semantic_sha256 = _sha256_payload(
        _artifact_plan_semantic_payload(artifact_plan_payload)
    )
    artifact_plan_mirror_sha256 = ""
    artifact_plan_mirror_semantic_sha256 = ""
    artifact_plan_mirror_synchronized = False
    if compatibility_artifact_plan_status == "validated":
        validate_artifact_plan_payload(
            artifact_plan_mirror_payload,
            error_prefix=(
                "artifact_preparation_artifact_plan_invalid:"
                "paper_package_artifact_plan_json"
            ),
        )
        artifact_plan_mirror_sha256 = _sha256_payload(artifact_plan_mirror_payload)
        artifact_plan_mirror_semantic_sha256 = _sha256_payload(
            _artifact_plan_semantic_payload(artifact_plan_mirror_payload)
        )
        artifact_plan_mirror_synchronized = (
            artifact_plan_semantic_sha256 == artifact_plan_mirror_semantic_sha256
        )

    plotting_payloads = _validate_plotting_payloads_for_artifact_preparation(
        paths=paths,
        artifact_plan_payload=artifact_plan_payload,
        invalid_error_prefix="artifact_preparation_plotting_outputs_invalid",
    )
    visual_qa_payload = plotting_payloads["artifact_visual_qa"]
    visual_qa_summary = _visual_qa_summary_from_payload(visual_qa_payload)
    asset_contract_summary = _build_asset_contract_summary(
        paths=paths,
        artifact_visual_qa_payload=visual_qa_payload,
        invalid_error_prefix="artifact_preparation_plotting_outputs_invalid",
    )
    artifact_review_adapter_input_payload = _read_json(
        Path(paths["artifact_review_adapter_input_path"])
    )
    artifact_review_adapter_output_payload = _read_json(
        Path(paths["artifact_review_adapter_output_path"])
    )
    artifact_review_adapter_status_payload = _read_json(
        Path(paths["artifact_review_adapter_status_path"])
    )
    review_advisor = _as_dict(visual_qa_payload.get("review_advisor", {}))
    if not review_advisor:
        raise RuntimeError(
            "artifact_preparation_plotting_outputs_invalid:"
            "artifact_visual_qa_json:review_advisor"
        )
    if _as_text(review_advisor.get("adapter_seam", "")) != (
        "artifact_preparation_internal_review_adapter"
    ):
        raise RuntimeError(
            "artifact_preparation_plotting_outputs_invalid:"
            "artifact_visual_qa_json:review_advisor:adapter_seam"
        )
    if _as_text(review_advisor.get("adapter_scope", "")) != (
        "review_revision_advice_only"
    ):
        raise RuntimeError(
            "artifact_preparation_plotting_outputs_invalid:"
            "artifact_visual_qa_json:review_advisor:adapter_scope"
        )
    artifact_review_adapter = {
        "adapter_seam": "artifact_preparation_internal_review_adapter",
        "adapter_scope": "review_revision_advice_only",
        "input_json": str(paths["artifact_review_adapter_input_path"]),
        "output_json": str(paths["artifact_review_adapter_output_path"]),
        "status_json": str(paths["artifact_review_adapter_status_path"]),
        "adapter_input_sha256": _sha256_payload(
            artifact_review_adapter_input_payload
        ),
        "adapter_output_sha256": _sha256_payload(
            artifact_review_adapter_output_payload
        ),
        "adapter_status_sha256": _sha256_payload(
            artifact_review_adapter_status_payload
        ),
        "advice_summary": _artifact_review_adapter_summary_from_payload(
            visual_qa_payload
        ),
        "authority_boundary": {
            "deterministic_qa_owned_by_fixed_python": True,
            "advisor_may_not_set_approved": True,
            "advisor_may_not_clear_qa_gate_blocking_ids": True,
            "advisor_may_not_write_assets": True,
        },
    }
    expected_review_advisor_hashes = {
        "input_json": str(paths["artifact_review_adapter_input_path"]),
        "output_json": str(paths["artifact_review_adapter_output_path"]),
        "status_json": str(paths["artifact_review_adapter_status_path"]),
        "adapter_input_sha256": artifact_review_adapter["adapter_input_sha256"],
        "adapter_output_sha256": artifact_review_adapter["adapter_output_sha256"],
        "adapter_status_sha256": artifact_review_adapter["adapter_status_sha256"],
    }
    for field_name, expected_value in expected_review_advisor_hashes.items():
        if _as_text(review_advisor.get(field_name, "")) != expected_value:
            raise RuntimeError(
                "artifact_preparation_plotting_outputs_invalid:"
                f"artifact_visual_qa_json:review_advisor:{field_name}"
            )
    materialized_outputs = {
        "artifact_plan_json": str(paths["artifact_plan_path"]),
        "paper_package_artifact_plan_json": str(
            paths["paper_package_artifact_plan_path"]
        ),
        "artifact_planning_bundle_json": str(paths["artifact_planning_bundle_path"]),
        "plot_bundle_json": str(paths["plot_bundle_path"]),
        "paper_figure_data_json": str(paths["paper_figure_data_path"]),
        "figure_manifest_json": str(paths["figure_manifest_path"]),
        "figure_review_json": str(paths["figure_review_path"]),
        "artifact_visual_qa_json": str(paths["artifact_visual_qa_path"]),
        "figure_cards_manifest_json": str(paths["figure_cards_manifest_path"]),
    }
    internal_advisory_outputs = {
        "artifact_review_adapter_input_json": str(
            paths["artifact_review_adapter_input_path"]
        ),
        "artifact_review_adapter_output_json": str(
            paths["artifact_review_adapter_output_path"]
        ),
        "artifact_review_adapter_status_json": str(
            paths["artifact_review_adapter_status_path"]
        ),
    }
    canonical_boundary_outputs = {
        output_key: materialized_outputs[output_key]
        for output_key in _ARTIFACT_PREPARATION_CANONICAL_BOUNDARY_OUTPUT_KEYS
    }
    compatibility_mirror_outputs = {
        output_key: materialized_outputs[output_key]
        for output_key in _ARTIFACT_PREPARATION_COMPATIBILITY_MIRROR_OUTPUT_KEYS
    }
    canonical_expected_outputs = [
        "artifact_plan.json",
        "paper_figure_data.json",
        "figure_manifest.json",
        "figure_review.json",
        "artifact_visual_qa.json",
        "figure_cards/manifest.json",
        "paper_stage_v2/bundles/artifact_preparation_bundle.json",
    ]
    compatibility_expected_outputs = [
        "paper_package_artifact_plan.json",
        "paper_stage_v2/bundles/artifact_planning_bundle.json",
        "paper_stage_v2/bundles/plot_bundle.json",
    ]
    canonical_completion_contract = {
        "scope": "artifact_preparation_canonical_boundary",
        "output_keys": list(_ARTIFACT_PREPARATION_CANONICAL_BOUNDARY_OUTPUT_KEYS),
        "expected_outputs": list(canonical_expected_outputs),
        "artifact_plan_contract_satisfied": True,
        "visual_qa_complete": True,
        "asset_contract_status": _as_text(
            asset_contract_summary.get("asset_contract_status", "satisfied"),
            default="satisfied",
        ),
        "completion_contract_satisfied": True,
    }
    canonical_boundary_policy = {
        "status": "canonical_boundary_outputs_only",
        "output_keys": list(_ARTIFACT_PREPARATION_CANONICAL_BOUNDARY_OUTPUT_KEYS),
        "expected_outputs": list(canonical_expected_outputs),
        "asset_contract_source": "asset_contract_summary",
        "visual_qa_source": "artifact_visual_qa.json",
        "preview_and_sidecar_policy": (
            "Preview PNGs and editable/vector sidecars are recorded in "
            "artifact_visual_qa.json, figure_cards/manifest.json, and "
            "asset_contract_summary; they are not canonical business "
            "expected outputs."
        ),
    }
    asset_boundary_policy = {
        "status": "explicit_asset_semantics",
        "canonical_asset_source": "asset_contract_summary.approved_artifacts",
        "table_canonical_asset_format": "tex",
        "table_data_asset_format": "csv",
        "data_figure_canonical_asset_format": "pdf",
        "figure_editable_sidecar_format": "svg",
        "preview_asset_format": "png",
        "method_overview_raster_policy": (
            "Raster-only method overview output must be recorded as an "
            "explicit fallback/preview asset and must not be promoted to a "
            "canonical vector paper asset."
        ),
    }
    compatibility_mirror_integrity = {
        "scope": "temporary_compatibility_artifact_mirror_integrity",
        "status": "validated",
        "mirror_output_keys": list(
            _ARTIFACT_PREPARATION_COMPATIBILITY_MIRROR_OUTPUT_KEYS
        ),
        "expected_outputs": list(compatibility_expected_outputs),
        "artifact_plan_mirror_status": compatibility_artifact_plan_status,
        "artifact_plan_semantic_mirror_synchronized": (
            artifact_plan_mirror_synchronized
        ),
        "compatibility_bundle_audit_performed": True,
        "compatibility_status": "temporary_transition_aid",
        "optional_mirror_policy": (
            "paper_package_artifact_plan.json is a temporary compatibility "
            "mirror. It is validated and drift-checked when present, but "
            "absence does not block artifact_preparation canonical boundary "
            "completion."
        ),
        "removal_condition": (
            "Remove this compatibility integrity gate after downstream callers "
            "consume artifact_preparation canonical outputs directly."
        ),
    }
    artifact_planner_adapter = {
        "adapter_seam": "artifact_preparation_internal_planner_adapter",
        "input_json": str(paths["artifact_planner_adapter_input_path"]),
        "output_json": str(paths["artifact_planner_adapter_output_path"]),
        "status_json": str(paths["artifact_planner_adapter_status_path"]),
        "adapter_input_sha256": _sha256_payload(adapter_input_payload),
        "adapter_output_sha256": _sha256_payload(adapter_output_payload),
        "adapter_status_sha256": _sha256_payload(adapter_status_payload),
        "adapter_execution_mode": _as_text(
            adapter_output_payload.get("adapter_execution_mode", "")
        ),
        "compatibility_fallback_used": bool(
            adapter_status_payload.get("compatibility_fallback_used", False)
        ),
        "removal_condition": _as_text(adapter_output_payload.get("removal_condition", "")),
    }
    compatibility_bundle_paths = {
        "artifact_planning_bundle_json": str(paths["artifact_planning_bundle_path"]),
        "plot_bundle_json": str(paths["plot_bundle_path"]),
    }
    compatibility_bundle_audit = {
        "artifact_planning_bundle_json": _compatibility_bundle_audit_row(
            path=Path(paths["artifact_planning_bundle_path"]),
            status=artifact_planning_bundle_status,
            canonical_owner_subflow_id="artifact_preparation",
            compatibility_owner_subflow_id="artifact_planning",
            canonical_internal_step_id="artifact_preparation_planning",
            canonical_entrypoint="build_artifact_planning_payloads",
            removal_condition=(
                "Remove after downstream callers no longer read "
                "artifact_planning_bundle.json as a compatibility artifact."
            ),
        ),
        "plot_bundle_json": _compatibility_bundle_audit_row(
            path=Path(paths["plot_bundle_path"]),
            status=plot_bundle_status,
            canonical_owner_subflow_id="artifact_preparation",
            compatibility_owner_subflow_id="artifact_plan_local_plotting",
            canonical_internal_step_id="artifact_preparation_rendering",
            compatibility_helper_entrypoint="run_artifact_plan_local_plotting",
            canonical_entrypoint="run_artifact_preparation_rendering",
            removal_condition=(
                "Remove after downstream callers no longer read "
                "plot_bundle.json as a compatibility artifact."
            ),
        ),
    }
    compatibility_materialized_output_files = {
        "artifact_planning": list(artifact_planning_output_files),
        "artifact_plan_local_plotting": list(plotting_output_files),
    }
    compatibility_source_bundle_sha256 = {
        "artifact_planning_bundle_json": compatibility_bundle_audit[
            "artifact_planning_bundle_json"
        ]["sha256"],
        "plot_bundle_json": compatibility_bundle_audit["plot_bundle_json"]["sha256"],
    }
    compatibility_bundle_audit_policy = {
        "status": "compatibility_audit_only",
        "source_role": "compatibility_audit_only",
        "completion_contract_participation": "excluded_from_canonical_completion",
        "canonical_completion_source": "canonical_completion_contract",
        "canonical_owner_subflow_id": "artifact_preparation",
        "alias_policy": "legacy_alias_fields_removed",
        "removal_condition": (
            "Remove this compatibility audit after downstream callers no longer "
            "need artifact_planning_bundle.json or plot_bundle.json."
        ),
    }
    return {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "artifact_preparation",
        "display_name": "artifact preparation",
        "bundle_path": str(paths["artifact_preparation_bundle_path"]),
        "status_file": str(paths["subflows_path"]),
        "implemented": True,
        "compatibility_status": "validated_internal_boundary",
        "legacy_subflow_ids": [
            "artifact_planning",
            "artifact_plan_local_plotting",
        ],
        "canonical_internal_step_ids": [
            "artifact_preparation_planning",
            "artifact_preparation_rendering",
            "artifact_preparation_review_advisory",
        ],
        "compatibility_internal_step_ids": [
            "artifact_plan_local_plotting",
        ],
        "internal_steps": [
            {
                "step_id": "artifact_preparation_planning",
                "legacy_subflow_id": "artifact_planning",
                "canonical_owner_subflow_id": "artifact_preparation",
                "canonical_internal_step_id": "artifact_preparation_planning",
                "canonical_planning_entrypoint": "build_artifact_planning_payloads",
                "bundle_json": str(paths["artifact_planning_bundle_path"]),
                "validated": artifact_planning_bundle_status == "validated",
                "compatibility_bundle_status": artifact_planning_bundle_status,
                "planner_adapter_output_json": str(
                    paths["artifact_planner_adapter_output_path"]
                ),
                "planner_adapter_execution_mode": _as_text(
                    adapter_output_payload.get("adapter_execution_mode", "")
                ),
                "canonical_output_keys": ["artifact_plan_json"],
                "compatibility_output_keys": ["paper_package_artifact_plan_json"],
            },
            {
                "step_id": "artifact_preparation_rendering",
                "legacy_subflow_id": "artifact_plan_local_plotting",
                "compatibility_bundle_subflow_id": "artifact_plan_local_plotting",
                "canonical_owner_subflow_id": "artifact_preparation",
                "canonical_internal_step_id": "artifact_preparation_rendering",
                "canonical_rendering_entrypoint": "run_artifact_preparation_rendering",
                "compatibility_helper_entrypoint": "run_artifact_plan_local_plotting",
                "bundle_json": str(paths["plot_bundle_path"]),
                "validated": plot_bundle_status == "validated",
                "compatibility_bundle_status": plot_bundle_status,
                "canonical_output_keys": [
                    "paper_figure_data_json",
                    "figure_manifest_json",
                    "figure_review_json",
                    "artifact_visual_qa_json",
                    "figure_cards_manifest_json",
                ],
                "compatibility_output_keys": ["plot_bundle_json"],
            },
            {
                "step_id": "artifact_preparation_review_advisory",
                "adapter_seam": "artifact_preparation_internal_review_adapter",
                "adapter_scope": "review_revision_advice_only",
                "decision_owner": "artifact_preparation_review_adapter",
                "input_json": str(paths["artifact_review_adapter_input_path"]),
                "output_json": str(paths["artifact_review_adapter_output_path"]),
                "status_json": str(paths["artifact_review_adapter_status_path"]),
                "validated": True,
                "canonical_owner_subflow_id": "artifact_preparation",
                "advice_only": True,
                "not_external_subflow": True,
                "authority_boundary": artifact_review_adapter["authority_boundary"],
            },
        ],
        "compatibility_bundle_paths": compatibility_bundle_paths,
        "compatibility_bundle_audit": compatibility_bundle_audit,
        "compatibility_bundle_audit_policy": compatibility_bundle_audit_policy,
        "compatibility_materialized_output_files": (
            compatibility_materialized_output_files
        ),
        "input_dependencies": [
            "governance_bundle.json",
            "evidence_packaging_bundle.json",
            "paper_package_manifest.json",
            "paper_package_registry.json",
            "paper_package_claim_graph.json",
        ],
        "governance_bundle_json": str(paths["governance_bundle_path"]),
        "governance_frozen_output_sha256": _as_dict(
            governance_bundle_payload.get("frozen_output_sha256", {})
        ),
        "evidence_packaging_bundle_json": str(paths["evidence_packaging_bundle_path"]),
        "source_evidence_output_sha256": _as_dict(
            evidence_bundle_payload.get("frozen_output_sha256", {})
        ),
        "source_package_sha256": dict(source_package_sha256),
        "expected_outputs": canonical_expected_outputs,
        "compatibility_expected_outputs": compatibility_expected_outputs,
        "materialized_outputs": materialized_outputs,
        "internal_advisory_outputs": internal_advisory_outputs,
        "canonical_boundary_outputs": canonical_boundary_outputs,
        "compatibility_mirror_outputs": compatibility_mirror_outputs,
        "compatibility_mirror_policy": {
            "status": "temporary_transition_aid",
            "mirror_output_keys": list(
                _ARTIFACT_PREPARATION_COMPATIBILITY_MIRROR_OUTPUT_KEYS
            ),
            "canonical_boundary_output_keys": list(
                _ARTIFACT_PREPARATION_CANONICAL_BOUNDARY_OUTPUT_KEYS
            ),
            "removal_condition": (
                "Remove compatibility mirror outputs after downstream callers "
                "consume artifact_preparation_bundle.json and artifact_plan.json "
                "without reading paper_package_artifact_plan.json, "
                "artifact_planning_bundle.json, or plot_bundle.json."
            ),
        },
        "artifact_plan_identity": {
            "canonical_artifact_plan_json": str(paths["artifact_plan_path"]),
            "canonical_subflow_id": _as_text(artifact_plan_payload.get("subflow_id", "")),
            "canonical_planning_owner": _as_text(
                artifact_plan_payload.get("planning_owner", "")
            ),
            "compatibility_artifact_plan_json": str(
                paths["paper_package_artifact_plan_path"]
            ),
            "compatibility_artifact_plan_status": compatibility_artifact_plan_status,
            "compatibility_subflow_id": _as_text(
                artifact_plan_mirror_payload.get("subflow_id", "")
            ),
            "compatibility_planning_owner": _as_text(
                artifact_plan_mirror_payload.get("planning_owner", "")
            ),
            "semantic_mirror_synchronized": artifact_plan_mirror_synchronized,
        },
        "artifact_planner_adapter": artifact_planner_adapter,
        "artifact_review_adapter": artifact_review_adapter,
        "artifact_review_advice_summary": artifact_review_adapter["advice_summary"],
        "canonical_outputs": {
            "artifact_plan_json": str(paths["artifact_plan_path"]),
            "paper_figure_data_json": str(paths["paper_figure_data_path"]),
            "figure_manifest_json": str(paths["figure_manifest_path"]),
            "figure_review_json": str(paths["figure_review_path"]),
            "artifact_visual_qa_json": str(paths["artifact_visual_qa_path"]),
            "figure_cards_manifest_json": str(paths["figure_cards_manifest_path"]),
        },
        "compatibility_outputs": {
            "paper_package_artifact_plan_json": str(
                paths["paper_package_artifact_plan_path"]
            ),
            "artifact_planning_bundle_json": str(paths["artifact_planning_bundle_path"]),
            "plot_bundle_json": str(paths["plot_bundle_path"]),
        },
        "canonical_artifact_plan_path": str(paths["artifact_plan_path"]),
        "compatibility_artifact_plan_path": str(paths["paper_package_artifact_plan_path"]),
        "artifact_plan_contract_satisfied": True,
        "canonical_completion_contract": canonical_completion_contract,
        "canonical_boundary_policy": canonical_boundary_policy,
        "asset_boundary_policy": asset_boundary_policy,
        "artifact_plan_sha256": artifact_plan_sha256,
        "compatibility_artifact_plan_sha256": artifact_plan_mirror_sha256,
        "artifact_plan_semantic_sha256": artifact_plan_semantic_sha256,
        "compatibility_artifact_plan_semantic_sha256": (
            artifact_plan_mirror_semantic_sha256
        ),
        "compatibility_artifact_plan_status": compatibility_artifact_plan_status,
        "artifact_plan_mirror_synchronized": artifact_plan_mirror_synchronized,
        "compatibility_mirror_integrity": compatibility_mirror_integrity,
        "compatibility_source_bundle_policy": {
            "status": "temporary_transition_aid",
            "source_role": "compatibility_audit_only",
            "completion_contract_participation": "excluded_from_canonical_completion",
            "source_bundle_keys": [
                "artifact_planning_bundle_json",
                "plot_bundle_json",
            ],
            "source_bundle_status": {
                "artifact_planning_bundle_json": artifact_planning_bundle_status,
                "plot_bundle_json": plot_bundle_status,
            },
            "canonical_boundary_proof": [
                "canonical_boundary_outputs",
                "output_payload_sha256",
                "asset_contract_summary",
                "canonical_completion_contract",
            ],
            "removal_condition": (
                "Remove this compatibility source audit after artifact_preparation "
                "construction no longer materializes legacy "
                "artifact_planning_bundle.json or plot_bundle.json for downstream "
                "compatibility."
            ),
        },
        "compatibility_source_bundle_sha256": compatibility_source_bundle_sha256,
        "output_payload_sha256": {
            output_key: _sha256_payload(_read_json(Path(output_path)))
            for output_key, output_path in materialized_outputs.items()
            if output_key in _ARTIFACT_PREPARATION_WRITEUP_BOUNDARY_OUTPUT_KEYS
        },
        "completion_contract_satisfied": True,
        "visual_qa_complete": True,
        "visual_qa_summary": visual_qa_summary,
        "asset_contract_summary": asset_contract_summary,
        "approved_artifact_summary": {
            "approved_main_figure_ids": _as_list(
                visual_qa_payload.get("approved_main_figure_ids", [])
            ),
            "approved_appendix_figure_ids": _as_list(
                visual_qa_payload.get("approved_appendix_figure_ids", [])
            ),
            "approved_main_table_ids": _as_list(
                visual_qa_payload.get("approved_main_table_ids", [])
            ),
            "approved_appendix_table_ids": _as_list(
                visual_qa_payload.get("approved_appendix_table_ids", [])
            ),
        },
        "removal_condition": (
            "Remove legacy compatibility outputs after downstream callers consume "
            "artifact_preparation_bundle.json plus artifact_plan.json directly and "
            "route_plot_hash_refresh is absorbed into writeup_input_materialization."
        ),
        "notes": [
            "Transitional artifact_preparation boundary for the A-block migration.",
            "The legacy artifact_planning and artifact_plan_local_plotting files are still written for downstream compatibility.",
            "The canonical completion contract is scoped to artifact_preparation boundary outputs; legacy internal bundles are recorded as compatibility audit-only sources.",
        ],
    }


def load_and_validate_artifact_preparation_bundle(
    *,
    paths: dict[str, Path],
    bundle_path: Path,
    missing_error_prefix: str,
    invalid_error_prefix: str,
    require_compatibility_bundles: bool = False,
) -> dict[str, Any]:
    payload = _read_json(bundle_path)
    if not payload:
        raise RuntimeError(f"{missing_error_prefix}:artifact_preparation_bundle_json")
    if _as_text(payload.get("schema_version", "")) != PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION:
        raise RuntimeError(f"{invalid_error_prefix}:schema_version")
    if _as_text(payload.get("subflow_id", "")) != "artifact_preparation":
        raise RuntimeError(f"{invalid_error_prefix}:subflow_id")
    if _as_text(payload.get("compatibility_status", "")) != "validated_internal_boundary":
        raise RuntimeError(f"{invalid_error_prefix}:compatibility_status")
    if _as_list(payload.get("legacy_subflow_ids", [])) != [
        "artifact_planning",
        "artifact_plan_local_plotting",
    ]:
        raise RuntimeError(f"{invalid_error_prefix}:legacy_subflow_ids")
    if _as_list(payload.get("canonical_internal_step_ids", [])) != [
        "artifact_preparation_planning",
        "artifact_preparation_rendering",
        "artifact_preparation_review_advisory",
    ]:
        raise RuntimeError(f"{invalid_error_prefix}:canonical_internal_step_ids")
    if _as_list(payload.get("compatibility_internal_step_ids", [])) != [
        "artifact_plan_local_plotting",
    ]:
        raise RuntimeError(f"{invalid_error_prefix}:compatibility_internal_step_ids")
    canonical_completion_contract = _as_dict(
        payload.get("canonical_completion_contract", {})
    )
    if _as_text(canonical_completion_contract.get("scope", "")) != (
        "artifact_preparation_canonical_boundary"
    ):
        raise RuntimeError(f"{invalid_error_prefix}:canonical_completion_contract:scope")
    if _as_list(canonical_completion_contract.get("output_keys", [])) != list(
        _ARTIFACT_PREPARATION_CANONICAL_BOUNDARY_OUTPUT_KEYS
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:canonical_completion_contract:output_keys"
        )
    if not bool(
        canonical_completion_contract.get("completion_contract_satisfied", False)
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:canonical_completion_contract:completion_contract_satisfied"
        )
    canonical_boundary_policy = _as_dict(payload.get("canonical_boundary_policy", {}))
    if _as_text(canonical_boundary_policy.get("status", "")) != (
        "canonical_boundary_outputs_only"
    ):
        raise RuntimeError(f"{invalid_error_prefix}:canonical_boundary_policy:status")
    if _as_list(canonical_boundary_policy.get("output_keys", [])) != list(
        _ARTIFACT_PREPARATION_CANONICAL_BOUNDARY_OUTPUT_KEYS
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:canonical_boundary_policy:output_keys"
        )
    if _as_list(canonical_boundary_policy.get("expected_outputs", [])) != (
        _as_list(canonical_completion_contract.get("expected_outputs", []))
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:canonical_boundary_policy:expected_outputs"
        )
    if _as_text(canonical_boundary_policy.get("asset_contract_source", "")) != (
        "asset_contract_summary"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:canonical_boundary_policy:asset_contract_source"
        )
    if _as_text(canonical_boundary_policy.get("visual_qa_source", "")) != (
        "artifact_visual_qa.json"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:canonical_boundary_policy:visual_qa_source"
        )
    if not _as_text(canonical_boundary_policy.get("preview_and_sidecar_policy", "")):
        raise RuntimeError(
            f"{invalid_error_prefix}:canonical_boundary_policy:preview_and_sidecar_policy"
        )
    asset_boundary_policy = _as_dict(payload.get("asset_boundary_policy", {}))
    expected_asset_boundary_policy = {
        "status": "explicit_asset_semantics",
        "canonical_asset_source": "asset_contract_summary.approved_artifacts",
        "table_canonical_asset_format": "tex",
        "table_data_asset_format": "csv",
        "data_figure_canonical_asset_format": "pdf",
        "figure_editable_sidecar_format": "svg",
        "preview_asset_format": "png",
    }
    for policy_key, expected_value in expected_asset_boundary_policy.items():
        if _as_text(asset_boundary_policy.get(policy_key, "")) != expected_value:
            raise RuntimeError(
                f"{invalid_error_prefix}:asset_boundary_policy:{policy_key}"
            )
    if not _as_text(asset_boundary_policy.get("method_overview_raster_policy", "")):
        raise RuntimeError(
            f"{invalid_error_prefix}:asset_boundary_policy:method_overview_raster_policy"
        )
    compatibility_mirror_integrity = _as_dict(
        payload.get("compatibility_mirror_integrity", {})
    )
    if _as_text(compatibility_mirror_integrity.get("scope", "")) != (
        "temporary_compatibility_artifact_mirror_integrity"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_mirror_integrity:scope"
        )
    if "legacy_bundle_integrity_checked" in compatibility_mirror_integrity:
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_mirror_integrity:"
            "legacy_bundle_integrity_checked"
        )
    if _as_text(compatibility_mirror_integrity.get("status", "")) != "validated":
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_mirror_integrity:status"
        )
    if _as_list(compatibility_mirror_integrity.get("mirror_output_keys", [])) != list(
        _ARTIFACT_PREPARATION_COMPATIBILITY_MIRROR_OUTPUT_KEYS
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_mirror_integrity:mirror_output_keys"
        )
    internal_steps = [
        dict(item)
        for item in _as_list(payload.get("internal_steps", []))
        if isinstance(item, dict)
    ]
    if [step.get("step_id") for step in internal_steps] != [
        "artifact_preparation_planning",
        "artifact_preparation_rendering",
        "artifact_preparation_review_advisory",
    ]:
        raise RuntimeError(f"{invalid_error_prefix}:internal_steps")
    planning_step = next(
        (
            step
            for step in internal_steps
            if _as_text(step.get("step_id", "")) == "artifact_preparation_planning"
        ),
        {},
    )
    if _as_text(planning_step.get("legacy_subflow_id", "")) != "artifact_planning":
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:planning:legacy_subflow_id"
        )
    if _as_text(planning_step.get("canonical_owner_subflow_id", "")) != (
        "artifact_preparation"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:planning:canonical_owner_subflow_id"
        )
    if _as_text(planning_step.get("canonical_internal_step_id", "")) != (
        "artifact_preparation_planning"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:planning:canonical_internal_step_id"
        )
    if _as_text(planning_step.get("canonical_planning_entrypoint", "")) != (
        "build_artifact_planning_payloads"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:planning:canonical_planning_entrypoint"
        )
    expected_internal_step_bundle_status = {
        "artifact_planning": _compatibility_bundle_status(
            Path(paths["artifact_planning_bundle_path"])
        ),
        "artifact_preparation_rendering": _compatibility_bundle_status(
            Path(paths["plot_bundle_path"])
        ),
    }
    if _as_text(planning_step.get("compatibility_bundle_status", "")) != (
        expected_internal_step_bundle_status["artifact_planning"]
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:planning:compatibility_bundle_status"
        )
    if bool(planning_step.get("validated", False)) != (
        expected_internal_step_bundle_status["artifact_planning"] == "validated"
    ):
        raise RuntimeError(f"{invalid_error_prefix}:internal_steps:planning:validated")
    if _as_text(planning_step.get("planner_adapter_output_json", "")) != str(
        paths["artifact_planner_adapter_output_path"]
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:planning:planner_adapter_output_json"
        )
    rendering_step = next(
        (
            step
            for step in internal_steps
            if _as_text(step.get("step_id", "")) == "artifact_preparation_rendering"
        ),
        {},
    )
    if _as_text(rendering_step.get("legacy_subflow_id", "")) != (
        "artifact_plan_local_plotting"
    ):
        raise RuntimeError(f"{invalid_error_prefix}:internal_steps:rendering:legacy_subflow_id")
    if _as_text(rendering_step.get("compatibility_bundle_status", "")) != (
        expected_internal_step_bundle_status["artifact_preparation_rendering"]
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:rendering:compatibility_bundle_status"
        )
    if bool(rendering_step.get("validated", False)) != (
        expected_internal_step_bundle_status["artifact_preparation_rendering"]
        == "validated"
    ):
        raise RuntimeError(f"{invalid_error_prefix}:internal_steps:rendering:validated")
    if _as_text(rendering_step.get("canonical_owner_subflow_id", "")) != (
        "artifact_preparation"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:rendering:canonical_owner_subflow_id"
        )
    if _as_text(rendering_step.get("canonical_internal_step_id", "")) != (
        "artifact_preparation_rendering"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:rendering:canonical_internal_step_id"
        )
    if _as_text(rendering_step.get("canonical_rendering_entrypoint", "")) != (
        "run_artifact_preparation_rendering"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:rendering:canonical_rendering_entrypoint"
        )
    if _as_text(rendering_step.get("compatibility_helper_entrypoint", "")) != (
        "run_artifact_plan_local_plotting"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:rendering:compatibility_helper_entrypoint"
        )
    review_advisory_step = next(
        (
            step
            for step in internal_steps
            if _as_text(step.get("step_id", "")) == "artifact_preparation_review_advisory"
        ),
        {},
    )
    if _as_text(review_advisory_step.get("adapter_seam", "")) != (
        "artifact_preparation_internal_review_adapter"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:review_advisory:adapter_seam"
        )
    if _as_text(review_advisory_step.get("adapter_scope", "")) != (
        "review_revision_advice_only"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:review_advisory:adapter_scope"
        )
    if _as_text(review_advisory_step.get("decision_owner", "")) != (
        "artifact_preparation_review_adapter"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:review_advisory:decision_owner"
        )
    if _as_text(review_advisory_step.get("input_json", "")) != str(
        paths["artifact_review_adapter_input_path"]
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:review_advisory:input_json"
        )
    if _as_text(review_advisory_step.get("output_json", "")) != str(
        paths["artifact_review_adapter_output_path"]
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:review_advisory:output_json"
        )
    if _as_text(review_advisory_step.get("status_json", "")) != str(
        paths["artifact_review_adapter_status_path"]
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:review_advisory:status_json"
        )
    if not bool(review_advisory_step.get("validated", False)):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:review_advisory:validated"
        )
    if not bool(review_advisory_step.get("advice_only", False)):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:review_advisory:advice_only"
        )
    if not bool(review_advisory_step.get("not_external_subflow", False)):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:review_advisory:not_external_subflow"
        )
    expected_review_authority_boundary = {
        "deterministic_qa_owned_by_fixed_python": True,
        "advisor_may_not_set_approved": True,
        "advisor_may_not_clear_qa_gate_blocking_ids": True,
        "advisor_may_not_write_assets": True,
    }
    if _as_dict(review_advisory_step.get("authority_boundary", {})) != (
        expected_review_authority_boundary
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:internal_steps:review_advisory:authority_boundary"
        )

    expected_compatibility_bundle_paths = {
        "artifact_planning_bundle_json": str(paths["artifact_planning_bundle_path"]),
        "plot_bundle_json": str(paths["plot_bundle_path"]),
    }
    compatibility_bundle_paths = _as_dict(
        payload.get("compatibility_bundle_paths", {})
    )
    if compatibility_bundle_paths != expected_compatibility_bundle_paths:
        raise RuntimeError(f"{invalid_error_prefix}:compatibility_bundle_paths")

    compatibility_bundle_audit_policy = _as_dict(
        payload.get("compatibility_bundle_audit_policy", {})
    )
    if _as_text(compatibility_bundle_audit_policy.get("status", "")) != (
        "compatibility_audit_only"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_bundle_audit_policy:status"
        )
    if _as_text(compatibility_bundle_audit_policy.get("source_role", "")) != (
        "compatibility_audit_only"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_bundle_audit_policy:source_role"
        )
    if _as_text(
        compatibility_bundle_audit_policy.get("completion_contract_participation", "")
    ) != "excluded_from_canonical_completion":
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_bundle_audit_policy:"
            "completion_contract_participation"
        )
    if _as_text(
        compatibility_bundle_audit_policy.get("canonical_completion_source", "")
    ) != "canonical_completion_contract":
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_bundle_audit_policy:"
            "canonical_completion_source"
        )
    if _as_text(
        compatibility_bundle_audit_policy.get("canonical_owner_subflow_id", "")
    ) != "artifact_preparation":
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_bundle_audit_policy:"
            "canonical_owner_subflow_id"
        )
    if _as_text(compatibility_bundle_audit_policy.get("alias_policy", "")) != (
        "legacy_alias_fields_removed"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_bundle_audit_policy:alias_policy"
        )
    if not _as_text(compatibility_bundle_audit_policy.get("removal_condition", "")):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_bundle_audit_policy:"
            "removal_condition"
        )

    expected_source_bundle_status = {
        "artifact_planning_bundle_json": _compatibility_bundle_status(
            Path(paths["artifact_planning_bundle_path"])
        ),
        "plot_bundle_json": _compatibility_bundle_status(Path(paths["plot_bundle_path"])),
    }
    compatibility_artifact_plan_status = _compatibility_artifact_plan_status(paths)
    if _as_text(payload.get("governance_bundle_json", "")) != str(
        Path(paths["governance_bundle_path"])
    ):
        raise RuntimeError(f"{invalid_error_prefix}:governance_bundle_json")
    if _as_text(payload.get("evidence_packaging_bundle_json", "")) != str(
        Path(paths["evidence_packaging_bundle_path"])
    ):
        raise RuntimeError(f"{invalid_error_prefix}:evidence_packaging_bundle_json")
    governance_bundle_payload = load_and_validate_governance_bundle(
        paths=paths,
        bundle_path=Path(paths["governance_bundle_path"]),
        missing_error_prefix="artifact_preparation_bundle_missing_or_invalid_input",
        invalid_error_prefix="artifact_preparation_bundle_governance_bundle_invalid",
    )
    if _as_dict(payload.get("governance_frozen_output_sha256", {})) != _as_dict(
        governance_bundle_payload.get("frozen_output_sha256", {})
    ):
        raise RuntimeError(f"{invalid_error_prefix}:governance_frozen_output_sha256")
    evidence_bundle_payload = load_and_validate_evidence_packaging_bundle(
        paths=paths,
        bundle_path=Path(paths["evidence_packaging_bundle_path"]),
        missing_error_prefix="artifact_preparation_bundle_missing_or_invalid_input",
        invalid_error_prefix="artifact_preparation_bundle_evidence_bundle_invalid",
    )
    if _as_dict(payload.get("source_evidence_output_sha256", {})) != _as_dict(
        evidence_bundle_payload.get("frozen_output_sha256", {})
    ):
        raise RuntimeError(f"{invalid_error_prefix}:source_evidence_output_sha256")
    if _as_dict(payload.get("source_package_sha256", {})) != _package_source_sha256(paths):
        raise RuntimeError(f"{invalid_error_prefix}:source_package_sha256")
    source_bundle_sha256 = _as_dict(
        payload.get("compatibility_source_bundle_sha256", {})
    )
    actual_source_bundle_sha256 = {
        "artifact_planning_bundle_json": (
            _sha256_payload(_read_json(Path(paths["artifact_planning_bundle_path"])))
            if expected_source_bundle_status["artifact_planning_bundle_json"]
            == "validated"
            else ""
        ),
        "plot_bundle_json": (
            _sha256_payload(_read_json(Path(paths["plot_bundle_path"])))
            if expected_source_bundle_status["plot_bundle_json"] == "validated"
            else ""
        ),
    }
    if (
        require_compatibility_bundles
        and source_bundle_sha256 != actual_source_bundle_sha256
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_source_bundle_sha256"
        )

    compatibility_bundle_audit = _as_dict(
        payload.get("compatibility_bundle_audit", {})
    )
    if require_compatibility_bundles:
        for bundle_key, expected_path in expected_compatibility_bundle_paths.items():
            row = _as_dict(compatibility_bundle_audit.get(bundle_key, {}))
            if _as_text(row.get("path", "")) != expected_path:
                raise RuntimeError(
                    f"{invalid_error_prefix}:compatibility_mirror_integrity:"
                    f"compatibility_bundle_audit:{bundle_key}:path"
                )
            if _as_text(row.get("status", "")) != expected_source_bundle_status[bundle_key]:
                raise RuntimeError(
                    f"{invalid_error_prefix}:compatibility_mirror_integrity:"
                    f"compatibility_bundle_audit:{bundle_key}:status"
                )
            if _as_text(row.get("sha256", "")) != actual_source_bundle_sha256[bundle_key]:
                raise RuntimeError(
                    f"{invalid_error_prefix}:compatibility_mirror_integrity:"
                    f"compatibility_bundle_audit:{bundle_key}:sha256"
                )
            if _as_text(row.get("source_role", "")) != "compatibility_audit_only":
                raise RuntimeError(
                    f"{invalid_error_prefix}:compatibility_mirror_integrity:"
                    f"compatibility_bundle_audit:{bundle_key}:source_role"
                )
            if _as_text(row.get("completion_contract_participation", "")) != (
                "excluded_from_canonical_completion"
            ):
                raise RuntimeError(
                    f"{invalid_error_prefix}:compatibility_mirror_integrity:"
                    f"compatibility_bundle_audit:{bundle_key}:completion_contract_participation"
                )
            if _as_text(row.get("canonical_owner_subflow_id", "")) != (
                "artifact_preparation"
            ):
                raise RuntimeError(
                    f"{invalid_error_prefix}:compatibility_mirror_integrity:"
                    f"compatibility_bundle_audit:{bundle_key}:canonical_owner_subflow_id"
                )
        artifact_planning_bundle_row = _as_dict(
            compatibility_bundle_audit.get("artifact_planning_bundle_json", {})
        )
        if _as_text(
            artifact_planning_bundle_row.get("compatibility_owner_subflow_id", "")
        ) != "artifact_planning":
            raise RuntimeError(
                f"{invalid_error_prefix}:compatibility_mirror_integrity:"
                "compatibility_bundle_audit:artifact_planning_bundle_json:"
                "compatibility_owner_subflow_id"
            )
        if _as_text(
            artifact_planning_bundle_row.get("canonical_internal_step_id", "")
        ) != "artifact_preparation_planning":
            raise RuntimeError(
                f"{invalid_error_prefix}:compatibility_mirror_integrity:"
                "compatibility_bundle_audit:artifact_planning_bundle_json:"
                "canonical_internal_step_id"
            )
        plot_bundle_row = _as_dict(compatibility_bundle_audit.get("plot_bundle_json", {}))
        if _as_text(plot_bundle_row.get("compatibility_owner_subflow_id", "")) != (
            "artifact_plan_local_plotting"
        ):
            raise RuntimeError(
                f"{invalid_error_prefix}:compatibility_mirror_integrity:"
                "compatibility_bundle_audit:plot_bundle_json:"
                "compatibility_owner_subflow_id"
            )
        if _as_text(plot_bundle_row.get("canonical_internal_step_id", "")) != (
            "artifact_preparation_rendering"
        ):
            raise RuntimeError(
                f"{invalid_error_prefix}:compatibility_mirror_integrity:"
                "compatibility_bundle_audit:plot_bundle_json:canonical_internal_step_id"
            )
        if _as_text(plot_bundle_row.get("canonical_entrypoint", "")) != (
            "run_artifact_preparation_rendering"
        ):
            raise RuntimeError(
                f"{invalid_error_prefix}:compatibility_mirror_integrity:"
                "compatibility_bundle_audit:plot_bundle_json:canonical_entrypoint"
            )
        if _as_text(plot_bundle_row.get("compatibility_helper_entrypoint", "")) != (
            "run_artifact_plan_local_plotting"
        ):
            raise RuntimeError(
                f"{invalid_error_prefix}:compatibility_mirror_integrity:"
                "compatibility_bundle_audit:plot_bundle_json:"
                "compatibility_helper_entrypoint"
            )

    compatibility_materialized_output_files = _as_dict(
        payload.get("compatibility_materialized_output_files", {})
    )

    materialized_outputs = _as_dict(payload.get("materialized_outputs", {}))
    expected_materialized_outputs = {
        "artifact_plan_json": str(paths["artifact_plan_path"]),
        "paper_package_artifact_plan_json": str(
            paths["paper_package_artifact_plan_path"]
        ),
        "artifact_planning_bundle_json": str(paths["artifact_planning_bundle_path"]),
        "plot_bundle_json": str(paths["plot_bundle_path"]),
        "paper_figure_data_json": str(paths["paper_figure_data_path"]),
        "figure_manifest_json": str(paths["figure_manifest_path"]),
        "figure_review_json": str(paths["figure_review_path"]),
        "artifact_visual_qa_json": str(paths["artifact_visual_qa_path"]),
        "figure_cards_manifest_json": str(paths["figure_cards_manifest_path"]),
    }
    expected_canonical_expected_outputs = [
        "artifact_plan.json",
        "paper_figure_data.json",
        "figure_manifest.json",
        "figure_review.json",
        "artifact_visual_qa.json",
        "figure_cards/manifest.json",
        "paper_stage_v2/bundles/artifact_preparation_bundle.json",
    ]
    expected_compatibility_expected_outputs = [
        "paper_package_artifact_plan.json",
        "paper_stage_v2/bundles/artifact_planning_bundle.json",
        "paper_stage_v2/bundles/plot_bundle.json",
    ]
    if _as_list(payload.get("expected_outputs", [])) != expected_canonical_expected_outputs:
        raise RuntimeError(f"{invalid_error_prefix}:expected_outputs")
    if _as_list(payload.get("compatibility_expected_outputs", [])) != (
        expected_compatibility_expected_outputs
    ):
        raise RuntimeError(f"{invalid_error_prefix}:compatibility_expected_outputs")
    if _as_list(canonical_completion_contract.get("expected_outputs", [])) != (
        expected_canonical_expected_outputs
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:canonical_completion_contract:expected_outputs"
        )
    if _as_list(compatibility_mirror_integrity.get("expected_outputs", [])) != (
        expected_compatibility_expected_outputs
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_mirror_integrity:expected_outputs"
        )
    if materialized_outputs != expected_materialized_outputs:
        raise RuntimeError(f"{invalid_error_prefix}:materialized_outputs")
    expected_internal_advisory_outputs = {
        "artifact_review_adapter_input_json": str(
            paths["artifact_review_adapter_input_path"]
        ),
        "artifact_review_adapter_output_json": str(
            paths["artifact_review_adapter_output_path"]
        ),
        "artifact_review_adapter_status_json": str(
            paths["artifact_review_adapter_status_path"]
        ),
    }
    if _as_dict(payload.get("internal_advisory_outputs", {})) != (
        expected_internal_advisory_outputs
    ):
        raise RuntimeError(f"{invalid_error_prefix}:internal_advisory_outputs")
    artifact_planner_adapter = _as_dict(payload.get("artifact_planner_adapter", {}))
    if not artifact_planner_adapter:
        raise RuntimeError(f"{invalid_error_prefix}:artifact_planner_adapter")
    expected_adapter_paths = {
        "input_json": str(paths["artifact_planner_adapter_input_path"]),
        "output_json": str(paths["artifact_planner_adapter_output_path"]),
        "status_json": str(paths["artifact_planner_adapter_status_path"]),
    }
    for row_key, expected_path in expected_adapter_paths.items():
        if _as_text(artifact_planner_adapter.get(row_key, "")) != expected_path:
            raise RuntimeError(
                f"{invalid_error_prefix}:artifact_planner_adapter:{row_key}"
            )
    adapter_input_payload = _read_json(Path(paths["artifact_planner_adapter_input_path"]))
    adapter_output_payload = _read_json(Path(paths["artifact_planner_adapter_output_path"]))
    adapter_status_payload = _read_json(Path(paths["artifact_planner_adapter_status_path"]))
    if _as_text(artifact_planner_adapter.get("adapter_input_sha256", "")) != _sha256_payload(
        adapter_input_payload
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_planner_adapter:adapter_input_sha256"
        )
    if _as_text(artifact_planner_adapter.get("adapter_output_sha256", "")) != _sha256_payload(
        adapter_output_payload
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_planner_adapter:adapter_output_sha256"
        )
    if _as_text(artifact_planner_adapter.get("adapter_status_sha256", "")) != _sha256_payload(
        adapter_status_payload
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_planner_adapter:adapter_status_sha256"
        )
    if _as_text(artifact_planner_adapter.get("adapter_execution_mode", "")) != _as_text(
        adapter_status_payload.get("adapter_execution_mode", "")
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_planner_adapter:adapter_execution_mode"
        )
    if bool(artifact_planner_adapter.get("compatibility_fallback_used", False)) != bool(
        adapter_status_payload.get("compatibility_fallback_used", False)
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_planner_adapter:compatibility_fallback_used"
        )
    artifact_review_adapter = _as_dict(payload.get("artifact_review_adapter", {}))
    if not artifact_review_adapter:
        raise RuntimeError(f"{invalid_error_prefix}:artifact_review_adapter")
    expected_review_adapter_paths = {
        "input_json": str(paths["artifact_review_adapter_input_path"]),
        "output_json": str(paths["artifact_review_adapter_output_path"]),
        "status_json": str(paths["artifact_review_adapter_status_path"]),
    }
    for row_key, expected_path in expected_review_adapter_paths.items():
        if _as_text(artifact_review_adapter.get(row_key, "")) != expected_path:
            raise RuntimeError(
                f"{invalid_error_prefix}:artifact_review_adapter:{row_key}"
            )
    if _as_text(artifact_review_adapter.get("adapter_seam", "")) != (
        "artifact_preparation_internal_review_adapter"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_review_adapter:adapter_seam"
        )
    if _as_text(artifact_review_adapter.get("adapter_scope", "")) != (
        "review_revision_advice_only"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_review_adapter:adapter_scope"
        )
    artifact_review_adapter_input_payload = _read_json(
        Path(paths["artifact_review_adapter_input_path"])
    )
    artifact_review_adapter_output_payload = _read_json(
        Path(paths["artifact_review_adapter_output_path"])
    )
    artifact_review_adapter_status_payload = _read_json(
        Path(paths["artifact_review_adapter_status_path"])
    )
    if _as_text(artifact_review_adapter.get("adapter_input_sha256", "")) != (
        _sha256_payload(artifact_review_adapter_input_payload)
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_review_adapter:adapter_input_sha256"
        )
    if _as_text(artifact_review_adapter.get("adapter_output_sha256", "")) != (
        _sha256_payload(artifact_review_adapter_output_payload)
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_review_adapter:adapter_output_sha256"
        )
    if _as_text(artifact_review_adapter.get("adapter_status_sha256", "")) != (
        _sha256_payload(artifact_review_adapter_status_payload)
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_review_adapter:adapter_status_sha256"
        )
    if _as_text(artifact_review_adapter_output_payload.get("adapter_input_sha256", "")) != (
        _sha256_payload(artifact_review_adapter_input_payload)
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_review_adapter:output_adapter_input_sha256"
        )
    if _as_text(artifact_review_adapter_status_payload.get("adapter_input_sha256", "")) != (
        _sha256_payload(artifact_review_adapter_input_payload)
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_review_adapter:status_adapter_input_sha256"
        )
    if _as_text(artifact_review_adapter_status_payload.get("adapter_output_sha256", "")) != (
        _sha256_payload(artifact_review_adapter_output_payload)
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_review_adapter:status_adapter_output_sha256"
        )
    if _as_text(artifact_review_adapter_status_payload.get("adapter_scope", "")) != (
        "review_revision_advice_only"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_review_adapter:status_adapter_scope"
        )
    if _as_dict(artifact_review_adapter.get("authority_boundary", {})) != (
        expected_review_authority_boundary
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_review_adapter:authority_boundary"
        )
    expected_canonical_boundary_outputs = {
        key: expected_materialized_outputs[key]
        for key in _ARTIFACT_PREPARATION_CANONICAL_BOUNDARY_OUTPUT_KEYS
    }
    if _as_dict(payload.get("canonical_boundary_outputs", {})) != (
        expected_canonical_boundary_outputs
    ):
        raise RuntimeError(f"{invalid_error_prefix}:canonical_boundary_outputs")
    expected_compatibility_mirror_outputs = {
        key: expected_materialized_outputs[key]
        for key in _ARTIFACT_PREPARATION_COMPATIBILITY_MIRROR_OUTPUT_KEYS
    }
    if _as_dict(payload.get("compatibility_mirror_outputs", {})) != (
        expected_compatibility_mirror_outputs
    ):
        raise RuntimeError(f"{invalid_error_prefix}:compatibility_mirror_outputs")
    compatibility_mirror_policy = _as_dict(
        payload.get("compatibility_mirror_policy", {})
    )
    if _as_text(compatibility_mirror_policy.get("status", "")) != (
        "temporary_transition_aid"
    ):
        raise RuntimeError(f"{invalid_error_prefix}:compatibility_mirror_policy:status")
    if _as_list(compatibility_mirror_policy.get("mirror_output_keys", [])) != list(
        _ARTIFACT_PREPARATION_COMPATIBILITY_MIRROR_OUTPUT_KEYS
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_mirror_policy:mirror_output_keys"
        )
    if _as_list(
        compatibility_mirror_policy.get("canonical_boundary_output_keys", [])
    ) != list(_ARTIFACT_PREPARATION_CANONICAL_BOUNDARY_OUTPUT_KEYS):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_mirror_policy:canonical_boundary_output_keys"
        )
    if not _as_text(compatibility_mirror_policy.get("removal_condition", "")):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_mirror_policy:removal_condition"
        )
    compatibility_source_bundle_policy = _as_dict(
        payload.get("compatibility_source_bundle_policy", {})
    )
    if _as_text(compatibility_source_bundle_policy.get("status", "")) != (
        "temporary_transition_aid"
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_source_bundle_policy:status"
        )
    if _as_list(compatibility_source_bundle_policy.get("source_bundle_keys", [])) != [
        "artifact_planning_bundle_json",
        "plot_bundle_json",
    ]:
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_source_bundle_policy:source_bundle_keys"
        )
    if _as_dict(
        compatibility_source_bundle_policy.get("source_bundle_status", {})
    ) != expected_source_bundle_status:
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_source_bundle_policy:source_bundle_status"
        )
    if _as_list(
        compatibility_source_bundle_policy.get("canonical_boundary_proof", [])
    ) != [
        "canonical_boundary_outputs",
        "output_payload_sha256",
        "asset_contract_summary",
        "canonical_completion_contract",
    ]:
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_source_bundle_policy:canonical_boundary_proof"
        )
    if not _as_text(
        compatibility_source_bundle_policy.get("removal_condition", "")
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_source_bundle_policy:removal_condition"
        )
    if _as_dict(payload.get("canonical_outputs", {})) != {
        key: expected_materialized_outputs[key]
        for key in (
            "artifact_plan_json",
            "paper_figure_data_json",
            "figure_manifest_json",
            "figure_review_json",
            "artifact_visual_qa_json",
            "figure_cards_manifest_json",
        )
    }:
        raise RuntimeError(f"{invalid_error_prefix}:canonical_outputs")
    if _as_dict(payload.get("compatibility_outputs", {})) != {
        "paper_package_artifact_plan_json": str(
            paths["paper_package_artifact_plan_path"]
        ),
        "artifact_planning_bundle_json": str(paths["artifact_planning_bundle_path"]),
        "plot_bundle_json": str(paths["plot_bundle_path"]),
    }:
        raise RuntimeError(f"{invalid_error_prefix}:compatibility_outputs")
    if _as_text(payload.get("canonical_artifact_plan_path", "")) != str(
        paths["artifact_plan_path"]
    ):
        raise RuntimeError(f"{invalid_error_prefix}:canonical_artifact_plan_path")
    if _as_text(payload.get("compatibility_artifact_plan_path", "")) != str(
        paths["paper_package_artifact_plan_path"]
    ):
        raise RuntimeError(f"{invalid_error_prefix}:compatibility_artifact_plan_path")
    if not bool(payload.get("artifact_plan_contract_satisfied", False)):
        raise RuntimeError(f"{invalid_error_prefix}:artifact_plan_contract_satisfied")
    if not bool(
        canonical_completion_contract.get("artifact_plan_contract_satisfied", False)
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:canonical_completion_contract:"
            "artifact_plan_contract_satisfied"
        )
    if not bool(canonical_completion_contract.get("visual_qa_complete", False)):
        raise RuntimeError(
            f"{invalid_error_prefix}:canonical_completion_contract:visual_qa_complete"
        )
    if _as_text(payload.get("compatibility_artifact_plan_status", "")) != (
        compatibility_artifact_plan_status
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_artifact_plan_status"
        )
    artifact_plan_mirror_synchronized = bool(
        payload.get("artifact_plan_mirror_synchronized", False)
    )
    if compatibility_artifact_plan_status == "not_materialized" and (
        artifact_plan_mirror_synchronized
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_mirror_integrity:"
            "artifact_plan_mirror_synchronized"
        )
    if _as_text(
        compatibility_mirror_integrity.get("artifact_plan_mirror_status", "")
    ) != compatibility_artifact_plan_status:
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_mirror_integrity:"
            "artifact_plan_mirror_status"
        )
    semantic_mirror_synchronized = bool(
        compatibility_mirror_integrity.get(
            "artifact_plan_semantic_mirror_synchronized", False
        )
    )
    if compatibility_artifact_plan_status == "not_materialized" and (
        semantic_mirror_synchronized
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_mirror_integrity:"
            "artifact_plan_semantic_mirror_synchronized"
        )
    if not _as_text(
        compatibility_mirror_integrity.get("optional_mirror_policy", "")
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_mirror_integrity:"
            "optional_mirror_policy"
        )
    if require_compatibility_bundles and not bool(
        compatibility_mirror_integrity.get("compatibility_bundle_audit_performed", False)
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:compatibility_mirror_integrity:"
            "compatibility_bundle_audit_performed"
        )
    if not bool(payload.get("completion_contract_satisfied", False)):
        raise RuntimeError(f"{invalid_error_prefix}:completion_contract_satisfied")
    if not bool(payload.get("visual_qa_complete", False)):
        raise RuntimeError(f"{invalid_error_prefix}:visual_qa_complete")

    output_payload_sha256 = _as_dict(payload.get("output_payload_sha256", {}))
    expected_output_payload_sha256 = {
        output_key: _sha256_payload(_read_json(Path(output_path)))
        for output_key, output_path in materialized_outputs.items()
        if output_key in _ARTIFACT_PREPARATION_WRITEUP_BOUNDARY_OUTPUT_KEYS
    }
    current_output_payload_sha256 = {
        output_key: _as_text(output_payload_sha256.get(output_key, ""))
        for output_key in _ARTIFACT_PREPARATION_WRITEUP_BOUNDARY_OUTPUT_KEYS
        if output_key in output_payload_sha256
    }
    if current_output_payload_sha256 != expected_output_payload_sha256:
        for output_key, expected_sha in expected_output_payload_sha256.items():
            if _as_text(current_output_payload_sha256.get(output_key, "")) != expected_sha:
                raise RuntimeError(
                    f"{invalid_error_prefix}:output_payload_sha256:{output_key}"
                )
        raise RuntimeError(f"{invalid_error_prefix}:output_payload_sha256")

    artifact_visual_qa_payload = _read_json(Path(paths["artifact_visual_qa_path"]))
    visual_artifact_ids = {
        _as_text(item.get("artifact_id", ""))
        for item in _as_list(artifact_visual_qa_payload.get("visual_artifacts", []))
        if isinstance(item, dict) and _as_text(item.get("artifact_id", ""))
    }
    evidence_ids_by_artifact = {
        _as_text(item.get("artifact_id", "")): {
            _as_text(evidence_id)
            for evidence_id in _as_list(item.get("data_source_ids", []))
            if _as_text(evidence_id)
        }
        for item in _as_list(artifact_visual_qa_payload.get("visual_artifacts", []))
        if isinstance(item, dict) and _as_text(item.get("artifact_id", ""))
    }
    known_evidence_ids = {
        evidence_id
        for evidence_ids in evidence_ids_by_artifact.values()
        for evidence_id in evidence_ids
    }
    for index, review_row in enumerate(
        _as_list(artifact_review_adapter_output_payload.get("artifact_reviews", []))
    ):
        if not isinstance(review_row, dict):
            raise RuntimeError(
                f"{invalid_error_prefix}:artifact_review_adapter:artifact_reviews[{index}]"
            )
        artifact_id = _as_text(review_row.get("artifact_id", ""))
        if artifact_id not in visual_artifact_ids:
            raise RuntimeError(
                f"{invalid_error_prefix}:artifact_review_adapter:unknown_artifact_id:{artifact_id}"
            )
        affected_artifact_ids = _required_string_list(
            [_as_text(item) for item in _as_list(review_row.get("affected_artifact_ids", []))]
        )
        if artifact_id not in affected_artifact_ids:
            raise RuntimeError(
                f"{invalid_error_prefix}:artifact_review_adapter:affected_artifact_ids:{artifact_id}"
            )
        for affected_id in affected_artifact_ids:
            if affected_id not in visual_artifact_ids:
                raise RuntimeError(
                    f"{invalid_error_prefix}:artifact_review_adapter:unknown_artifact_id:{affected_id}"
                )
        source_evidence_ids = _required_string_list(
            [_as_text(item) for item in _as_list(review_row.get("source_evidence_ids", []))]
        )
        artifact_evidence_ids = evidence_ids_by_artifact.get(artifact_id, set())
        for evidence_id in source_evidence_ids:
            if evidence_id not in known_evidence_ids:
                raise RuntimeError(
                    f"{invalid_error_prefix}:artifact_review_adapter:unknown_evidence_id:{evidence_id}"
                )
            if artifact_evidence_ids and evidence_id not in artifact_evidence_ids:
                raise RuntimeError(
                    f"{invalid_error_prefix}:artifact_review_adapter:artifact_evidence_id_mismatch:{artifact_id}:{evidence_id}"
                )
    review_advisor = _as_dict(artifact_visual_qa_payload.get("review_advisor", {}))
    if not review_advisor:
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_visual_qa_json:review_advisor"
        )
    expected_review_advisor_values = {
        "adapter_seam": "artifact_preparation_internal_review_adapter",
        "adapter_scope": "review_revision_advice_only",
        "decision_owner": "artifact_preparation_review_adapter",
        "input_json": str(paths["artifact_review_adapter_input_path"]),
        "output_json": str(paths["artifact_review_adapter_output_path"]),
        "status_json": str(paths["artifact_review_adapter_status_path"]),
        "adapter_input_sha256": _sha256_payload(artifact_review_adapter_input_payload),
        "adapter_output_sha256": _sha256_payload(artifact_review_adapter_output_payload),
        "adapter_status_sha256": _sha256_payload(artifact_review_adapter_status_payload),
    }
    for field_name, expected_value in expected_review_advisor_values.items():
        if _as_text(review_advisor.get(field_name, "")) != expected_value:
            raise RuntimeError(
                f"{invalid_error_prefix}:artifact_visual_qa_json:review_advisor:{field_name}"
            )
    expected_review_advice_summary = _artifact_review_adapter_summary_from_payload(
        artifact_visual_qa_payload
    )
    if _as_dict(artifact_review_adapter.get("advice_summary", {})) != (
        expected_review_advice_summary
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_review_adapter:advice_summary"
        )
    if _as_dict(
        artifact_review_adapter_status_payload.get("advice_summary", {})
    ) != expected_review_advice_summary:
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_review_adapter:status_advice_summary"
        )
    artifact_review_advice_summary = _as_dict(
        payload.get("artifact_review_advice_summary", {})
    )
    _reject_open_ended_artifact_review_advice_fields(artifact_review_advice_summary)
    if artifact_review_advice_summary != (
        expected_review_advice_summary
    ):
        raise RuntimeError(f"{invalid_error_prefix}:artifact_review_advice_summary")
    if _as_dict(review_advisor.get("advice_summary", {})) != (
        expected_review_advice_summary
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_visual_qa_json:review_advisor:advice_summary"
        )
    if _as_dict(review_advisor.get("authority_boundary", {})) != (
        expected_review_authority_boundary
    ):
        raise RuntimeError(
            f"{invalid_error_prefix}:artifact_visual_qa_json:review_advisor:authority_boundary"
        )
    expected_asset_contract_summary = _build_asset_contract_summary(
        paths=paths,
        artifact_visual_qa_payload=artifact_visual_qa_payload,
        invalid_error_prefix=invalid_error_prefix,
    )
    if _as_dict(payload.get("asset_contract_summary", {})) != expected_asset_contract_summary:
        raise RuntimeError(f"{invalid_error_prefix}:asset_contract_summary")
    return payload


def _build_planning_units(
    *,
    claim_graph: dict[str, Any],
    registry: dict[str, Any],
    copied_artifact_inventory: list[dict[str, Any]],
    gaps: list[str],
) -> list[dict[str, Any]]:
    claims = _as_list(claim_graph.get("claims", []))
    claim_ids = [
        _as_text(item.get("claim_id", ""))
        for item in claims
        if isinstance(item, dict) and _as_text(item.get("claim_id", ""))
    ]
    fallback_claim_refs = claim_ids[:1]
    metric_evidence_ids = _required_string_list(
        [
            _as_text(item.get("evidence_id", ""))
            for item in _as_list(registry.get("evidence_items", []))
            if isinstance(item, dict)
            and item.get("evidence_type") in {"final_metric", "stage_metric", "ablation_row"}
            and _as_text(item.get("evidence_id", ""))
        ]
    )
    ablation_evidence_ids = _required_string_list(
        [
            _as_text(item.get("evidence_id", ""))
            for item in _as_list(registry.get("evidence_items", []))
            if isinstance(item, dict)
            and item.get("evidence_type") == "ablation_row"
            and _as_text(item.get("evidence_id", ""))
        ]
    )
    stage_row_evidence_ids = _required_string_list(
        [
            _as_text(item.get("evidence_id", ""))
            for item in _as_list(registry.get("evidence_items", []))
            if isinstance(item, dict)
            and item.get("evidence_type") == "stage_summary_row"
            and _as_text(item.get("evidence_id", ""))
        ]
    )
    fallback_evidence_refs = (
        metric_evidence_ids[:2]
        or stage_row_evidence_ids[:2]
        or ablation_evidence_ids[:2]
    )
    copied_execution_artifacts = [
        _as_text(item.get("copied_path", ""))
        for item in copied_artifact_inventory
        if isinstance(item, dict)
        and item.get("source_scope") == "execution_artifacts"
        and item.get("copied")
        and _as_text(item.get("copied_path", ""))
    ]
    copied_stage_artifacts = [
        _as_text(item.get("copied_path", ""))
        for item in copied_artifact_inventory
        if isinstance(item, dict)
        and item.get("source_scope") == "stage_summary_rows"
        and item.get("copied")
        and _as_text(item.get("copied_path", ""))
    ]
    appendix_repro_artifacts = _required_string_list(
        copied_execution_artifacts[:4] + copied_stage_artifacts[:2]
    )
    has_appendix_repro_sources = bool(
        appendix_repro_artifacts
        or _as_dict(registry.get("dataset_manifest_summary", {}))
        or _as_dict(registry.get("run_manifest_summary", {}))
        or _as_dict(registry.get("final_result_summary", {}))
    )

    units: list[dict[str, Any]] = [
        {
            "artifact_unit_id": "text_goal_context",
            "unit_kind": "text",
            "target_section": "introduction",
            "placement_candidate": "main_text",
            "priority": 100,
            "claim_refs": claim_ids[:1],
            "evidence_refs": metric_evidence_ids[:2],
            "required_copied_artifacts": [],
            "plotting_instructions": {
                "status": "not_applicable",
                "figure_family": "not_applicable",
                "supported_visual_form_policies": ["not_applicable_for_text"],
                "registry_filter": {"evidence_types": []},
            },
            "status_placeholder": "not_started",
        }
    ]

    if metric_evidence_ids or stage_row_evidence_ids:
        units.append(
            {
                "artifact_unit_id": "table_evidence_snapshot",
                "unit_kind": "table",
                "target_section": "experiments",
                "placement_candidate": "main_text",
                "priority": 90,
                "claim_refs": claim_ids[:2],
                "evidence_refs": metric_evidence_ids[:6] or stage_row_evidence_ids[:6],
                "required_copied_artifacts": copied_execution_artifacts[:4],
                "plotting_instructions": {
                    "status": "not_applicable",
                    "figure_family": "not_applicable",
                    "supported_visual_form_policies": ["not_applicable_for_table"],
                    "registry_filter": {"evidence_types": []},
                },
                "status_placeholder": "not_started",
            }
        )

    if metric_evidence_ids:
        units.append(
            {
                "artifact_unit_id": "planned_figure_metric_overview",
                "unit_kind": "planned_figure",
                "target_section": "experiments",
                "placement_candidate": "main_text",
                "priority": 80,
                "claim_refs": claim_ids[:2],
                "evidence_refs": metric_evidence_ids[:8],
                "required_copied_artifacts": copied_execution_artifacts[:4],
                "plotting_instructions": {
                    "status": "not_started",
                    "figure_family": "metric_comparison",
                    "supported_visual_form_policies": [
                        "paired_bar_delta",
                        "grouped_bar",
                        "no_plot",
                    ],
                    "registry_filter": {
                        "evidence_types": [
                            "final_metric",
                            "stage_metric",
                            "ablation_row",
                        ]
                    },
                },
                "status_placeholder": "not_started",
            }
        )

    if ablation_evidence_ids:
        units.append(
            {
                "artifact_unit_id": "planned_figure_ablation_effects",
                "unit_kind": "planned_figure",
                "target_section": "experiments",
                "placement_candidate": "main_text",
                "priority": 70,
                "claim_refs": claim_ids[:2],
                "evidence_refs": ablation_evidence_ids[:8],
                "required_copied_artifacts": copied_execution_artifacts[:4],
                "plotting_instructions": {
                    "status": "not_started",
                    "figure_family": "controlled_ablation_effects",
                    "supported_visual_form_policies": [
                        "horizontal_bar_delta",
                        "grouped_bar",
                        "no_plot",
                    ],
                    "registry_filter": {
                        "evidence_types": ["ablation_row"]
                    },
                },
                "status_placeholder": "not_started",
            }
        )

    if len(stage_row_evidence_ids) > 1 or copied_stage_artifacts:
        units.append(
            {
                "artifact_unit_id": "planned_figure_stage_progress",
                "unit_kind": "planned_figure",
                "target_section": "experiments",
                "placement_candidate": "appendix",
                "priority": 60,
                "claim_refs": claim_ids[:2],
                "evidence_refs": stage_row_evidence_ids[:8],
                "required_copied_artifacts": copied_stage_artifacts[:6],
                "plotting_instructions": {
                    "status": "not_started",
                    "figure_family": "stage_progress",
                    "supported_visual_form_policies": [
                        "line_trend",
                        "no_plot",
                    ],
                    "registry_filter": {
                        "evidence_types": ["stage_summary_row", "stage_metric"]
                    },
                },
                "status_placeholder": "not_started",
            }
        )

    if has_appendix_repro_sources:
        units.append(
            {
                "artifact_unit_id": "table_reproducibility_snapshot",
                "unit_kind": "table",
                "target_section": "appendix",
                "placement_candidate": "appendix",
                "priority": 50,
                "claim_refs": fallback_claim_refs,
                "evidence_refs": stage_row_evidence_ids[:4] or metric_evidence_ids[:2],
                "required_copied_artifacts": appendix_repro_artifacts,
                "plotting_instructions": {
                    "status": "not_applicable",
                    "figure_family": "not_applicable",
                    "supported_visual_form_policies": ["not_applicable_for_table"],
                    "registry_filter": {"evidence_types": []},
                },
                "status_placeholder": "not_started",
            }
        )

    units.append(
        {
            "artifact_unit_id": "text_evidence_gap_summary",
            "unit_kind": "text",
            "target_section": "conclusion",
            "placement_candidate": "appendix" if gaps else "main_text",
            "priority": 40,
            "claim_refs": claim_ids[:2],
            "evidence_refs": fallback_evidence_refs,
            "required_copied_artifacts": [],
            "plotting_instructions": {
                "status": "not_applicable",
                "figure_family": "not_applicable",
                "supported_visual_form_policies": ["not_applicable_for_text"],
                "registry_filter": {"evidence_types": []},
            },
            "status_placeholder": "not_started",
        }
    )

    return units


def build_artifact_planning_payloads(
    *,
    paths: dict[str, Path],
    allow_compatibility_fallback: bool = False,
) -> dict[str, Any]:
    governance_inputs = load_and_validate_governance_inputs(
        path_refs=paths,
        error_prefix="artifact_planning",
    )
    governance_bundle_payload = load_and_validate_governance_bundle(
        paths=paths,
        bundle_path=Path(paths["governance_bundle_path"]),
        missing_error_prefix="artifact_planning_missing_or_invalid_input",
        invalid_error_prefix="artifact_planning_governance_bundle_invalid",
    )
    evidence_packaging_bundle_payload = load_and_validate_evidence_packaging_bundle(
        paths=paths,
        bundle_path=Path(paths["evidence_packaging_bundle_path"]),
        missing_error_prefix="artifact_planning_missing_or_invalid_input",
        invalid_error_prefix="artifact_planning_evidence_bundle_invalid",
    )
    paper_package_manifest = _required_json(
        path=Path(paths["paper_package_manifest_path"]),
        label="paper_package_manifest",
        expected_schema_version=PAPER_PACKAGE_MANIFEST_SCHEMA_VERSION,
    )
    registry = _required_json(
        path=Path(paths["paper_package_registry_path"]),
        label="paper_package_registry",
        expected_schema_version=PAPER_PACKAGE_REGISTRY_SCHEMA_VERSION,
    )
    claim_graph = _required_json(
        path=Path(paths["paper_package_claim_graph_path"]),
        label="paper_package_claim_graph",
        expected_schema_version=PAPER_PACKAGE_CLAIM_GRAPH_SCHEMA_VERSION,
    )
    copied_artifact_inventory = [
        row
        for row in _as_list(paper_package_manifest.get("copied_artifact_inventory", []))
        if isinstance(row, dict)
    ]
    gaps = [
        _as_text(item)
        for item in _as_list(paper_package_manifest.get("gaps", []))
        if _as_text(item)
    ]
    candidate_planning_units = _build_planning_units(
        claim_graph=claim_graph,
        registry=registry,
        copied_artifact_inventory=copied_artifact_inventory,
        gaps=gaps,
    )
    source_package_sha256 = _package_source_sha256(paths)
    adapter_input_payload = _artifact_planner_adapter_input_payload(
        paper_package_manifest=paper_package_manifest,
        registry=registry,
        claim_graph=claim_graph,
        governance_inputs=governance_inputs,
        source_package_sha256=source_package_sha256,
        candidate_planning_units=candidate_planning_units,
        gaps=gaps,
    )
    atomic_write_json(
        paths["artifact_planner_adapter_input_path"],
        adapter_input_payload,
        ensure_ascii=False,
        indent=2,
    )
    adapter_materialization = _materialize_artifact_planner_adapter_output(
        paths=paths,
        adapter_input_payload=adapter_input_payload,
        candidate_planning_units=candidate_planning_units,
        gaps=gaps,
        allow_compatibility_fallback=allow_compatibility_fallback,
    )
    adapter_output_payload = _as_dict(adapter_materialization["adapter_output"])
    adapter_status_payload = _as_dict(adapter_materialization["status"])
    planning_units = _as_list(adapter_output_payload.get("planning_units", []))
    placement_policy_lists = _as_dict(adapter_output_payload.get("planning_policy", {}))
    must_keep_main_text = _required_string_list(
        [_as_text(item) for item in _as_list(placement_policy_lists.get("must_keep_main_text", []))]
    )
    appendix_allowed = _required_string_list(
        [_as_text(item) for item in _as_list(placement_policy_lists.get("appendix_allowed", []))]
    )
    drop_allowed = _required_string_list(
        [_as_text(item) for item in _as_list(placement_policy_lists.get("drop_allowed", []))]
    )
    artifact_plan = {
        "schema_version": PAPER_PACKAGE_ARTIFACT_PLAN_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": _CANONICAL_ARTIFACT_PLAN_SUBFLOW_ID,
        "generated_at": utc_now_iso(),
        "experiment_id": _as_text(paper_package_manifest.get("experiment_id", "")),
        "planning_owner": _CANONICAL_ARTIFACT_PLAN_SUBFLOW_ID,
        "legacy_subflow_id": _LEGACY_ARTIFACT_PLAN_SUBFLOW_ID,
        "legacy_subflow_ids": [_LEGACY_ARTIFACT_PLAN_SUBFLOW_ID],
        "compatibility_status": "temporary_legacy_artifact_plan_alias",
        "removal_condition": (
            "Remove paper_package_artifact_plan.json after downstream callers consume "
            "artifact_plan.json as the canonical artifact_preparation plan."
        ),
        "source_package_sha256": source_package_sha256,
        "planner_adapter_contract": {
            "adapter_seam": "artifact_preparation_internal_planner_adapter",
            "adapter_input_json": str(paths["artifact_planner_adapter_input_path"]),
            "adapter_output_json": str(paths["artifact_planner_adapter_output_path"]),
            "adapter_status_json": str(paths["artifact_planner_adapter_status_path"]),
            "adapter_scope": "planning_decisions_only",
            "adapter_input_sha256": _sha256_payload(adapter_input_payload),
            "adapter_output_sha256": _sha256_payload(adapter_output_payload),
            "adapter_execution_mode": _as_text(
                adapter_output_payload.get("adapter_execution_mode", "")
            ),
            "compatibility_fallback_used": bool(
                adapter_status_payload.get("compatibility_fallback_used", False)
            ),
            "removal_condition": _as_text(adapter_output_payload.get("removal_condition", "")),
        },
        "planning_policy": {
            "must_keep_main_text": must_keep_main_text,
            "appendix_allowed": appendix_allowed,
            "drop_allowed": drop_allowed,
            "core_artifact_labels": _as_dict(
                governance_inputs["paper_stage_policy"].get("core_artifact_labels", {})
            ),
            "waivable_rule_ids": _required_string_list(
                [
                    _as_text(item)
                    for item in _as_list(
                        governance_inputs["submission_readiness_contract"].get(
                            "waivable_rule_ids",
                            [],
                        )
                    )
                ]
            ),
        },
        "planner_decision_contract": _planner_decision_contract_payload(),
        "planning_units": planning_units,
    }
    validate_artifact_plan_payload(
        artifact_plan,
        error_prefix="artifact_planning_invalid_output",
    )
    legacy_artifact_plan = deepcopy(artifact_plan)
    legacy_artifact_plan["subflow_id"] = _LEGACY_ARTIFACT_PLAN_SUBFLOW_ID
    legacy_artifact_plan["planning_owner"] = _LEGACY_ARTIFACT_PLAN_SUBFLOW_ID
    legacy_artifact_plan["canonical_subflow_id"] = _CANONICAL_ARTIFACT_PLAN_SUBFLOW_ID
    legacy_artifact_plan["compatibility_status"] = (
        "temporary_paper_package_artifact_plan_mirror"
    )
    validate_artifact_plan_payload(
        legacy_artifact_plan,
        error_prefix="artifact_planning_invalid_output:legacy_mirror",
    )
    bundle_payload = {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "artifact_planning",
        "display_name": "artifact planning",
        "bundle_path": str(paths["artifact_planning_bundle_path"]),
        "status_file": str(paths["subflows_path"]),
        "implemented": True,
        "input_dependencies": [
            "governance_bundle.json",
            "evidence_packaging_bundle.json",
            "submission_readiness_contract.json",
            "reference_exemplar_profile.json",
            "paper_stage_policy.json",
            "venue_profile.json",
            "paper_package_manifest.json",
            "paper_package_registry.json",
            "paper_package_claim_graph.json",
        ],
        "expected_outputs": [
            "paper_package_artifact_plan.json",
            "artifact_plan.json",
        ],
        "materialized_outputs": {
            "paper_package_artifact_plan_json": str(paths["paper_package_artifact_plan_path"]),
            "artifact_plan_json": str(paths["artifact_plan_path"]),
        },
        "governance_bundle_json": str(paths["governance_bundle_path"]),
        "governance_frozen_output_sha256": _as_dict(
            governance_bundle_payload.get("frozen_output_sha256", {})
        ),
        "evidence_packaging_bundle_json": str(paths["evidence_packaging_bundle_path"]),
        "source_evidence_output_sha256": _as_dict(
            evidence_packaging_bundle_payload.get("frozen_output_sha256", {})
        ),
        "source_package_sha256": dict(source_package_sha256),
        "artifact_planner_adapter": {
            "adapter_seam": "artifact_preparation_internal_planner_adapter",
            "input_json": str(paths["artifact_planner_adapter_input_path"]),
            "output_json": str(paths["artifact_planner_adapter_output_path"]),
            "status_json": str(paths["artifact_planner_adapter_status_path"]),
            "adapter_scope": "planning_decisions_only",
            "adapter_input_sha256": _sha256_payload(adapter_input_payload),
            "adapter_output_sha256": _sha256_payload(adapter_output_payload),
            "adapter_status_sha256": _sha256_payload(adapter_status_payload),
            "adapter_execution_mode": _as_text(
                adapter_output_payload.get("adapter_execution_mode", "")
            ),
            "compatibility_fallback_used": bool(
                adapter_status_payload.get("compatibility_fallback_used", False)
            ),
            "removal_condition": _as_text(adapter_output_payload.get("removal_condition", "")),
        },
        "artifact_plan_output_sha256": {
            "paper_package_artifact_plan_json": _sha256_payload(legacy_artifact_plan),
            "artifact_plan_json": _sha256_payload(artifact_plan),
        },
        "governance_input_paths": governance_inputs["governance_input_paths"],
        "governance_summary": governance_inputs["governance_summary"],
        "planning_summary": {
            "planning_unit_count": len(planning_units),
            "candidate_planning_unit_count": len(candidate_planning_units),
            "must_keep_main_text_count": len(must_keep_main_text),
            "appendix_allowed_count": len(appendix_allowed),
            "drop_allowed_count": len(drop_allowed),
            "adapter_execution_mode": _as_text(
                adapter_output_payload.get("adapter_execution_mode", "")
            ),
            "compatibility_fallback_used": bool(
                adapter_status_payload.get("compatibility_fallback_used", False)
            ),
        },
        "notes": [
            "Artifact planning is materialized downstream of evidence packaging and separated from evidence assembly.",
            "Planner-owned artifact decisions are materialized from the artifact_preparation internal planner adapter output.",
            "Deterministic planning remains only as an explicitly marked compatibility fallback.",
        ],
    }
    output_files = [
        str(paths["paper_package_artifact_plan_path"]),
        str(paths["artifact_plan_path"]),
    ]
    return {
        "paper_package_artifact_plan": legacy_artifact_plan,
        "artifact_plan_mirror": artifact_plan,
        "bundle_payload": bundle_payload,
        "output_files": output_files,
    }


def run_artifact_preparation(
    *,
    paths: dict[str, Path],
    allow_compatibility_fallback: bool = False,
) -> dict[str, Any]:
    from .plotting import run_artifact_preparation_rendering

    artifact_planning_payloads = build_artifact_planning_payloads(
        paths=paths,
        allow_compatibility_fallback=allow_compatibility_fallback,
    )
    atomic_write_json(
        paths["paper_package_artifact_plan_path"],
        artifact_planning_payloads["paper_package_artifact_plan"],
        ensure_ascii=False,
        indent=2,
    )
    atomic_write_json(
        paths["artifact_plan_path"],
        artifact_planning_payloads["artifact_plan_mirror"],
        ensure_ascii=False,
        indent=2,
    )
    atomic_write_json(
        paths["artifact_planning_bundle_path"],
        artifact_planning_payloads["bundle_payload"],
        ensure_ascii=False,
        indent=2,
    )

    plotting_payloads = run_artifact_preparation_rendering(paths=paths)
    if not plotting_payloads.get("completion_contract_satisfied", False):
        blocking_issues = list(plotting_payloads.get("completion_blocking_issues", []))
        if not blocking_issues:
            blocking_issues = list(plotting_payloads.get("missing_core_outputs", []))
        raise RuntimeError(
            "artifact_preparation_rendering completion contract unsatisfied: "
            + ", ".join(str(item) for item in blocking_issues[:8])
        )

    artifact_preparation_bundle_payload = build_artifact_preparation_bundle_payload(
        paths=paths,
        artifact_planning_output_files=artifact_planning_payloads["output_files"],
        plotting_output_files=plotting_payloads["output_files"],
    )
    atomic_write_json(
        paths["artifact_preparation_bundle_path"],
        artifact_preparation_bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    plotting_output_files = [
        *plotting_payloads["output_files"],
        str(paths["artifact_preparation_bundle_path"]),
    ]
    artifact_preparation_output_files = [
        str(paths["artifact_plan_path"]),
        *plotting_output_files,
    ]
    return {
        "artifact_planning": artifact_planning_payloads,
        "plotting": plotting_payloads,
        "artifact_preparation_bundle": artifact_preparation_bundle_payload,
        "artifact_planning_output_files": artifact_planning_payloads["output_files"],
        "plotting_output_files": plotting_output_files,
        "artifact_preparation_output_files": artifact_preparation_output_files,
    }
