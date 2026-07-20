from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json

from .contracts import (
    BUSINESS_SUBFLOW_SPECS,
    LEGACY_A_BLOCK_COMPATIBILITY_SUBFLOW_SPECS,
    PAPER_PACKAGE_ARTIFACT_PLAN_SCHEMA_VERSION,
    PAPER_PACKAGE_CLAIM_GRAPH_SCHEMA_VERSION,
    PAPER_PACKAGE_MANIFEST_SCHEMA_VERSION,
    PAPER_PACKAGE_REGISTRY_SCHEMA_VERSION,
    PAPER_STAGE_V2_ARTIFACT_VISUAL_QA_SCHEMA_VERSION,
    PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_CLAIM_INDEX_SCHEMA_VERSION,
    PAPER_STAGE_V2_CITATION_PLANNING_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_EVIDENCE_INDEX_SCHEMA_VERSION,
    PAPER_STAGE_V2_FIGURE_INVENTORY_SCHEMA_VERSION,
    PAPER_STAGE_V2_IMPL,
    PAPER_STAGE_V2_IMPLEMENTATION_FORMULA_INVENTORY_SCHEMA_VERSION,
    PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION,
    PAPER_STAGE_V2_PAPER_CONTEXT_COMPACT_SCHEMA_VERSION,
    PAPER_STAGE_V2_PLANNER_INPUT_BUNDLE_SCHEMA_VERSION,
    PAPER_STAGE_V2_REFERENCE_EXEMPLAR_PROFILE_SCHEMA_VERSION,
    PAPER_STAGE_V2_REFERENCE_LAYOUT_PROFILE_SCHEMA_VERSION,
    PAPER_STAGE_V2_SECTION_SOURCE_PACKET_SCHEMA_VERSION,
    PAPER_STAGE_V2_SUBMISSION_READINESS_CONTRACT_SCHEMA_VERSION,
    PAPER_STAGE_V2_TABLE_INVENTORY_SCHEMA_VERSION,
    PAPER_STAGE_V2_VENUE_PROFILE_SCHEMA_VERSION,
    PAPER_STAGE_V2_WRITEUP_INPUTS_MANIFEST_SCHEMA_VERSION,
    PAPER_STAGE_V2_MANIFEST_SCHEMA_VERSION,
)
from .evidence_packaging import load_and_validate_evidence_packaging_bundle
from .artifact_planning import (
    load_and_validate_artifact_preparation_bundle,
    validate_artifact_plan_payload,
)
from .governance import (
    build_governance_summary_payload,
    load_and_validate_governance_bundle,
    validate_governance_freeze_payloads,
)
from .plotting import (
    FIGURE_CARDS_MANIFEST_SCHEMA_VERSION,
    PAPER_FIGURE_DATA_SCHEMA_VERSION,
    validate_artifact_visual_qa_against_paper_figure_data,
    validate_artifact_visual_qa_assets,
    validate_artifact_visual_qa_payload,
)
from .status import utc_now_iso


MAIN_SECTION_IDS: tuple[str, ...] = (
    "abstract",
    "introduction",
    "related_work",
    "methodology",
    "experiments",
    "conclusion",
)
ALL_SECTION_IDS: tuple[str, ...] = MAIN_SECTION_IDS + ("appendix",)
FORMALIZATION_ROW_SECTION_IDS: tuple[str, ...] = (
    "methodology",
    "experiments",
    "appendix",
)
SECTION_TITLES = {
    "abstract": "Abstract",
    "introduction": "Introduction",
    "related_work": "Related Work",
    "methodology": "Methodology",
    "experiments": "Experiments",
    "conclusion": "Conclusion",
    "appendix": "Appendix",
}
GOVERNANCE_INPUT_DEPENDENCIES = [
    "submission_readiness_contract.json",
    "reference_exemplar_profile.json",
    "paper_stage_policy.json",
    "venue_profile.json",
]
WRITEUP_INPUT_DEPENDENCIES = [
    "governance_bundle.json",
    "evidence_packaging_bundle.json",
    "artifact_preparation_bundle.json",
] + GOVERNANCE_INPUT_DEPENDENCIES + [
    "paper_package_manifest.json",
    "paper_package_registry.json",
    "paper_package_claim_graph.json",
    "claim_graph.json",
    "paper_stage_v2/implementation_formula_inventory.json",
    "artifact_plan.json",
    "paper_figure_data.json",
    "figure_manifest.json",
    "figure_review.json",
    "artifact_visual_qa.json",
    "figure_cards/manifest.json",
]
WRITEUP_INPUT_COMPATIBILITY_DEPENDENCIES = [
    "artifact_planning_bundle.json",
    "paper_package_artifact_plan.json",
]
WRITEUP_INPUT_EXPECTED_OUTPUTS = [
    "writeup_inputs/manifest.json",
    "writeup_inputs/paper_context_compact.json",
    "writeup_inputs/claim_index.json",
    "writeup_inputs/evidence_index.json",
    "writeup_inputs/figure_inventory.json",
    "writeup_inputs/table_inventory.json",
    "writeup_inputs/reference_layout_profile.json",
    "writeup_inputs/section_packets/abstract.json",
    "writeup_inputs/section_packets/introduction.json",
    "writeup_inputs/section_packets/related_work.json",
    "writeup_inputs/section_packets/methodology.json",
    "writeup_inputs/section_packets/experiments.json",
    "writeup_inputs/section_packets/conclusion.json",
    "writeup_inputs/section_packets/appendix.json",
    "paper_stage_v2/bundles/writeup_inputs_bundle.json",
    "paper_stage_v2/bundles/planner_input_bundle.json",
    "paper_stage_v2/bundles/citation_planning_bundle.json",
    "paper_stage_v2_manifest.json",
]
WRITEUP_INPUT_COMPATIBILITY_OUTPUTS = [
    "paper_stage_v2/bundles/hash_refresh_bundle.json",
]
WRITEUP_INPUT_SOURCE_PATH_KEYS: tuple[tuple[str, str], ...] = (
    ("governance_bundle_json", "governance_bundle_path"),
    ("evidence_packaging_bundle_json", "evidence_packaging_bundle_path"),
    ("artifact_preparation_bundle_json", "artifact_preparation_bundle_path"),
    ("submission_readiness_contract_json", "submission_readiness_contract_path"),
    ("reference_exemplar_profile_json", "reference_exemplar_profile_path"),
    ("paper_stage_policy_json", "paper_stage_policy_path"),
    ("venue_profile_json", "venue_profile_path"),
    ("paper_package_manifest_json", "paper_package_manifest_path"),
    ("paper_package_registry_json", "paper_package_registry_path"),
    ("paper_package_claim_graph_json", "paper_package_claim_graph_path"),
    ("claim_graph_json", "claim_graph_path"),
    ("implementation_formula_inventory_json", "implementation_formula_inventory_path"),
    ("artifact_plan_json", "artifact_plan_path"),
    ("paper_figure_data_json", "paper_figure_data_path"),
    ("figure_manifest_json", "figure_manifest_path"),
    ("figure_review_json", "figure_review_path"),
    ("artifact_visual_qa_json", "artifact_visual_qa_path"),
    ("figure_cards_manifest_json", "figure_cards_manifest_path"),
)
WRITEUP_INPUT_COMPATIBILITY_SOURCE_PATH_KEYS: tuple[tuple[str, str], ...] = (
    ("artifact_planning_bundle_json", "artifact_planning_bundle_path"),
    ("paper_package_artifact_plan_json", "paper_package_artifact_plan_path"),
)
WRITEUP_FREEZE_COMPAT_SUBFLOW_ID = "route_plot_hash_refresh"
WRITEUP_FREEZE_COMPAT_DISPLAY_NAME = "route plot / hash refresh"
WRITEUP_FREEZE_CANONICAL_OWNER_SUBFLOW_ID = "writeup_input_materialization"
WRITEUP_FREEZE_CANONICAL_OWNER_OUTPUT_KEY = "freeze_metadata"
WRITEUP_FREEZE_INPUT_DEPENDENCIES = [
    "artifact_plan.json",
    "paper_figure_data.json",
    "figure_manifest.json",
    "figure_review.json",
    "artifact_visual_qa.json",
    "figure_cards/manifest.json",
]
WRITEUP_FREEZE_EXPECTED_OUTPUTS = [
    "paper_stage_v2/bundles/hash_refresh_bundle.json",
    "paper_stage_v2_manifest.json",
]
WRITEUP_FREEZE_SOURCE_PATH_KEYS: tuple[tuple[str, str], ...] = (
    ("artifact_plan_json", "artifact_plan_path"),
    ("paper_figure_data_json", "paper_figure_data_path"),
    ("figure_manifest_json", "figure_manifest_path"),
    ("figure_review_json", "figure_review_path"),
    ("artifact_visual_qa_json", "artifact_visual_qa_path"),
    ("figure_cards_manifest_json", "figure_cards_manifest_path"),
)
WRITEUP_FREEZE_COMPATIBILITY_SOURCE_PATH_KEYS: tuple[tuple[str, str], ...] = (
    ("paper_package_artifact_plan_json", "paper_package_artifact_plan_path"),
)
WRITEUP_FREEZE_MANIFEST_STATUS_SPECS = (
    *BUSINESS_SUBFLOW_SPECS,
    *LEGACY_A_BLOCK_COMPATIBILITY_SUBFLOW_SPECS,
)


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _as_text(value: Any, default: str = "") -> str:
    text = str(value or default).strip()
    return text or default


def _normalize_string_list(value: Any) -> list[str]:
    result: list[str] = []
    for item in _as_list(value):
        text = _as_text(item)
        if text and text not in result:
            result.append(text)
    return result


def _artifact_kind(card: dict[str, Any]) -> str:
    kind = _as_text(card.get("artifact_kind", "")).lower()
    return kind if kind in {"figure", "table"} else "figure"


def _placement_policy(unit: dict[str, Any]) -> str:
    return _as_text(unit.get("placement_policy", ""))


def _placement_priority(unit: dict[str, Any]) -> int:
    policy = _placement_policy(unit)
    if policy == "must_keep_main_text":
        return 0
    if policy == "appendix_allowed":
        return 1
    if policy == "drop_allowed":
        return 2
    return 3


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha256_payload(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _relative_to(base: Path, target: Path) -> str:
    return os.path.relpath(target.resolve(), start=base.resolve()).replace("\\", "/")


def _portable_path_text(value: Path | str) -> str:
    return str(value).replace("\\", "/")


def _writeup_input_source_canonical_paths(paths: dict[str, Path]) -> dict[str, str]:
    return {
        source_key: str(paths[path_key])
        for source_key, path_key in WRITEUP_INPUT_SOURCE_PATH_KEYS
    }


def _writeup_input_source_sha256(paths: dict[str, Path]) -> dict[str, str]:
    return {
        source_key: _sha256_file(Path(paths[path_key]))
        for source_key, path_key in WRITEUP_INPUT_SOURCE_PATH_KEYS
    }


def _writeup_input_compatibility_source_paths(paths: dict[str, Path]) -> dict[str, str]:
    return {
        source_key: str(paths[path_key])
        for source_key, path_key in WRITEUP_INPUT_COMPATIBILITY_SOURCE_PATH_KEYS
    }


def _writeup_input_compatibility_source_status(paths: dict[str, Path]) -> dict[str, str]:
    return {
        source_key: (
            "materialized" if Path(paths[path_key]).is_file() else "not_materialized"
        )
        for source_key, path_key in WRITEUP_INPUT_COMPATIBILITY_SOURCE_PATH_KEYS
    }


def _writeup_input_compatibility_source_sha256(paths: dict[str, Path]) -> dict[str, str]:
    return {
        source_key: (
            _sha256_file(Path(paths[path_key]))
            if Path(paths[path_key]).is_file()
            else ""
        )
        for source_key, path_key in WRITEUP_INPUT_COMPATIBILITY_SOURCE_PATH_KEYS
    }


def _load_implementation_formula_inventory(paths: dict[str, Path]) -> dict[str, Any]:
    payload = _read_json(Path(paths["implementation_formula_inventory_path"]))
    if not payload:
        raise RuntimeError(
            "missing_or_invalid_required_writeup_input: implementation_formula_inventory_json"
        )
    if _as_text(payload.get("schema_version", "")) != (
        PAPER_STAGE_V2_IMPLEMENTATION_FORMULA_INVENTORY_SCHEMA_VERSION
    ):
        raise RuntimeError(
            "implementation_formula_inventory_contract_invalid:schema_version"
        )
    if _as_text(payload.get("subflow_id", "")) != "evidence_packaging":
        raise RuntimeError("implementation_formula_inventory_contract_invalid:subflow_id")
    status = _as_text(payload.get("status", ""))
    if status not in {"completed", "completed_absent"}:
        raise RuntimeError(
            "implementation_formula_inventory_contract_invalid:status:"
            + (status or "missing")
        )
    formula_candidates = [
        row
        for row in _as_list(payload.get("formula_candidates", []))
        if isinstance(row, dict)
    ]
    if status == "completed" and not formula_candidates:
        raise RuntimeError(
            "implementation_formula_inventory_contract_invalid:completed_without_candidates"
        )
    if status == "completed_absent" and formula_candidates:
        raise RuntimeError(
            "implementation_formula_inventory_contract_invalid:completed_absent_with_candidates"
        )
    return payload


def _project_formula_candidate_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "formula_id": _as_text(row.get("formula_id", "")),
        "latex": _as_text(row.get("latex", "")),
        "plain_english": _as_text(row.get("plain_english", "")),
        "variables": _as_dict(row.get("variables", {})),
        "source_ref": _as_text(row.get("source_ref", "")),
        "source_line_start": int(row.get("source_line_start", 0) or 0),
        "source_line_end": int(row.get("source_line_end", 0) or 0),
        "required_for_main_text": bool(row.get("required_for_main_text", False)),
        "linked_claim_ids": _normalize_string_list(row.get("linked_claim_ids", [])),
        "linked_evidence_ids": _normalize_string_list(
            row.get("linked_evidence_ids", [])
        ),
    }


def _formalization_rows_by_section(
    inventory_payload: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    rows_by_section: dict[str, list[dict[str, Any]]] = {
        section_id: [] for section_id in FORMALIZATION_ROW_SECTION_IDS
    }
    if _as_text(inventory_payload.get("status", "")) == "completed_absent":
        return rows_by_section
    for row in _as_list(inventory_payload.get("formula_candidates", [])):
        if not isinstance(row, dict):
            continue
        if _as_text(row.get("validation_status", "")) != "validated":
            continue
        section_target = _as_text(row.get("section_target", ""))
        if section_target not in rows_by_section:
            raise RuntimeError(
                "implementation_formula_inventory_contract_invalid:section_target:"
                + (section_target or "missing")
            )
        rows_by_section[section_target].append(_project_formula_candidate_row(row))
    return rows_by_section


def _writeup_input_compatibility_source_policy(
    compatibility_source_status: dict[str, str],
) -> dict[str, Any]:
    return {
        "status": "temporary_transition_aid",
        "field_role": "compatibility_audit_only",
        "source_role": "compatibility_audit_only",
        "completion_contract_participation": "excluded_from_canonical_completion",
        "dependencies": list(WRITEUP_INPUT_COMPATIBILITY_DEPENDENCIES),
        "source_keys": [
            source_key for source_key, _ in WRITEUP_INPUT_COMPATIBILITY_SOURCE_PATH_KEYS
        ],
        "source_status": dict(compatibility_source_status),
        "canonical_owner_subflow_id": "artifact_preparation",
        "canonical_owner_output_key": "canonical_boundary_outputs",
        "canonical_replacement_source_keys": {
            "artifact_planning_bundle_json": [
                "artifact_preparation_bundle_json",
            ],
            "paper_package_artifact_plan_json": [
                "artifact_plan_json",
                "artifact_preparation_bundle_json",
            ],
        },
        "downstream_consumption_policy": (
            "Downstream planner and citation bundles must use "
            "direct_source_canonical_paths and direct_source_sha256 for their "
            "completion boundary. Compatibility source fields are retained only "
            "for transition audit and removal checks."
        ),
        "optional_source_policy": (
            "Compatibility sources are hashed when present and recorded as "
            "not_materialized when absent; writeup input materialization must "
            "use artifact_preparation canonical boundary outputs as the source "
            "of truth."
        ),
        "removal_condition": (
            "Remove after downstream callers consume artifact_preparation "
            "canonical boundary outputs without reading artifact_planning_bundle.json "
            "or paper_package_artifact_plan.json."
        ),
    }


def _artifact_review_advice_materialization_payloads(
    *,
    artifact_preparation_bundle: dict[str, Any],
    artifact_preparation_bundle_path: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    advice_summary = _as_dict(
        artifact_preparation_bundle.get("artifact_review_advice_summary", {})
    )
    if not advice_summary:
        raise RuntimeError(
            "writeup_input_materialization_artifact_review_advice_invalid:missing"
        )
    expected_values = {
        "schema_version": "paper_stage_v2_artifact_review_advice_summary_v1",
        "adapter_seam": "artifact_preparation_internal_review_adapter",
        "adapter_scope": "review_revision_advice_only",
    }
    for field_name, expected_value in expected_values.items():
        if _as_text(advice_summary.get(field_name, "")) != expected_value:
            raise RuntimeError(
                "writeup_input_materialization_artifact_review_advice_invalid:"
                + field_name
            )
    if _as_text(advice_summary.get("review_status", "")) not in {
        "passed",
        "revision_recommended",
        "blocked",
    }:
        raise RuntimeError(
            "writeup_input_materialization_artifact_review_advice_invalid:"
            "review_status"
        )
    try:
        artifact_review_count = int(advice_summary.get("artifact_review_count", 0) or 0)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(
            "writeup_input_materialization_artifact_review_advice_invalid:"
            "artifact_review_count"
        ) from exc
    if artifact_review_count < 0:
        raise RuntimeError(
            "writeup_input_materialization_artifact_review_advice_invalid:"
            "artifact_review_count"
        )
    if not isinstance(advice_summary.get("status_counts", {}), dict):
        raise RuntimeError(
            "writeup_input_materialization_artifact_review_advice_invalid:"
            "status_counts"
        )
    artifact_reviews = _as_list(advice_summary.get("artifact_reviews", []))
    if not artifact_reviews:
        raise RuntimeError(
            "writeup_input_materialization_artifact_review_advice_invalid:"
            "artifact_reviews"
        )
    allowed_review_keys = {
        "artifact_id",
        "affected_artifact_ids",
        "source_evidence_ids",
        "review_status",
        "problems",
        "revision_actions",
        "label_compression_suggestions",
        "table_vs_figure_recommendation",
        "split_panel_or_appendix_suggestion",
    }
    forbidden_review_keys = {
        "next_step",
        "optimization_direction",
        "future_work",
        "next_step_advice",
        "future_optimization_advice",
    }
    for index, review in enumerate(artifact_reviews):
        if not isinstance(review, dict):
            raise RuntimeError(
                "writeup_input_materialization_artifact_review_advice_invalid:"
                f"artifact_reviews[{index}]"
            )
        review_keys = {str(key).strip() for key in review if str(key).strip()}
        if review_keys - allowed_review_keys:
            raise RuntimeError(
                "writeup_input_materialization_artifact_review_advice_invalid:"
                f"artifact_reviews[{index}]:unexpected_keys"
            )
        if review_keys & forbidden_review_keys:
            raise RuntimeError(
                "writeup_input_materialization_artifact_review_advice_invalid:"
                f"artifact_reviews[{index}]:open_ended_recommendation_field"
            )
        if _as_text(review.get("review_status", "")) not in {
            "passed",
            "revision_recommended",
            "blocked",
        }:
            raise RuntimeError(
                "writeup_input_materialization_artifact_review_advice_invalid:"
                f"artifact_reviews[{index}]:review_status"
            )
        for list_field in (
            "affected_artifact_ids",
            "source_evidence_ids",
            "problems",
            "revision_actions",
            "label_compression_suggestions",
        ):
            if not isinstance(review.get(list_field, []), list):
                raise RuntimeError(
                    "writeup_input_materialization_artifact_review_advice_invalid:"
                    f"artifact_reviews[{index}]:{list_field}"
                )
        for text_field in (
            "table_vs_figure_recommendation",
            "split_panel_or_appendix_suggestion",
        ):
            if not isinstance(review.get(text_field, ""), str):
                raise RuntimeError(
                    "writeup_input_materialization_artifact_review_advice_invalid:"
                    f"artifact_reviews[{index}]:{text_field}"
                )
    for field_name in ("affected_artifact_ids", "source_evidence_ids"):
        if not isinstance(advice_summary.get(field_name, []), list):
            raise RuntimeError(
                "writeup_input_materialization_artifact_review_advice_invalid:"
                + field_name
            )
    advice_source = {
        "source": "artifact_preparation_bundle_json",
        "source_path": str(artifact_preparation_bundle_path),
        "source_sha256": _sha256_file(artifact_preparation_bundle_path),
        "adapter_seam": "artifact_preparation_internal_review_adapter",
        "adapter_scope": "review_revision_advice_only",
        "authority": "advisory_only",
        "completion_contract_participation": "advisory_context_only",
        "deterministic_qa_owner": "fixed_python",
        "qa_pass_authority": "artifact_visual_qa_and_writeup_input_materialization_gates",
        "advisor_may_not_set_approved": True,
        "advisor_may_not_clear_qa_gate_blocking_ids": True,
        "advisor_may_not_write_assets": True,
    }
    return advice_summary, advice_source


def _writeup_freeze_source_canonical_paths(paths: dict[str, Path]) -> dict[str, str]:
    return {
        source_key: str(paths[path_key])
        for source_key, path_key in WRITEUP_FREEZE_SOURCE_PATH_KEYS
    }


def _writeup_freeze_source_sha256(paths: dict[str, Path]) -> dict[str, str]:
    return {
        source_key: _sha256_file(Path(paths[path_key]))
        for source_key, path_key in WRITEUP_FREEZE_SOURCE_PATH_KEYS
    }


def _writeup_freeze_compatibility_source_paths(
    paths: dict[str, Path],
) -> dict[str, str]:
    return {
        source_key: str(paths[path_key])
        for source_key, path_key in WRITEUP_FREEZE_COMPATIBILITY_SOURCE_PATH_KEYS
    }


def _writeup_freeze_compatibility_source_sha256(
    paths: dict[str, Path],
) -> dict[str, str]:
    return {
        source_key: (
            _sha256_file(Path(paths[path_key]))
            if Path(paths[path_key]).is_file()
            else ""
        )
        for source_key, path_key in WRITEUP_FREEZE_COMPATIBILITY_SOURCE_PATH_KEYS
    }


def _writeup_freeze_compatibility_source_status(
    paths: dict[str, Path],
) -> dict[str, str]:
    return {
        source_key: (
            "materialized" if Path(paths[path_key]).is_file() else "not_materialized"
        )
        for source_key, path_key in WRITEUP_FREEZE_COMPATIBILITY_SOURCE_PATH_KEYS
    }


def _writeup_freeze_approved_artifact_rows(
    artifact_visual_qa_payload: dict[str, Any],
) -> list[dict[str, Any]]:
    approved_rows: list[dict[str, Any]] = []
    for row in _as_list(artifact_visual_qa_payload.get("visual_artifacts", [])):
        if not isinstance(row, dict) or not bool(row.get("approved", False)):
            continue
        approved_rows.append(
            {
                "artifact_id": _as_text(row.get("artifact_id", "")),
                "artifact_kind": _as_text(row.get("artifact_kind", "")).lower(),
                "role": _as_text(row.get("role", "main"), default="main").lower(),
                "section_key": _as_text(row.get("section_key", "")),
                "review_status": _as_text(row.get("review_status", "")),
                "qa_gate_required": bool(row.get("qa_gate_required", False)),
                "figure_path": _as_text(row.get("figure_path", "")),
                "asset_paths": {
                    key: _as_text(value)
                    for key, value in sorted(
                        _as_dict(row.get("asset_paths", {})).items()
                    )
                    if _as_text(value)
                },
                "canonical_asset_path": _as_text(row.get("canonical_asset_path", "")),
                "data_asset_path": _as_text(row.get("data_asset_path", "")),
                "preview_asset_path": _as_text(row.get("preview_asset_path", "")),
                "editable_sidecar_path": _as_text(row.get("editable_sidecar_path", "")),
                "asset_semantics": _as_dict(row.get("asset_semantics", {})),
                "claim_ids": _normalize_string_list(row.get("claim_ids", [])),
                "data_source_ids": _normalize_string_list(row.get("data_source_ids", [])),
            }
        )
    return approved_rows


def _build_writeup_freeze_artifact_set_manifest(
    artifact_visual_qa_payload: dict[str, Any],
) -> dict[str, Any]:
    approved_artifacts = _writeup_freeze_approved_artifact_rows(
        artifact_visual_qa_payload
    )
    return {
        "approved_artifact_count": len(approved_artifacts),
        "approved_main_figure_ids": [
            row["artifact_id"]
            for row in approved_artifacts
            if row["artifact_kind"] == "figure" and row["role"] == "main"
        ],
        "approved_appendix_figure_ids": [
            row["artifact_id"]
            for row in approved_artifacts
            if row["artifact_kind"] == "figure" and row["role"] == "appendix"
        ],
        "approved_main_table_ids": [
            row["artifact_id"]
            for row in approved_artifacts
            if row["artifact_kind"] == "table" and row["role"] == "main"
        ],
        "approved_appendix_table_ids": [
            row["artifact_id"]
            for row in approved_artifacts
            if row["artifact_kind"] == "table" and row["role"] == "appendix"
        ],
        "approved_artifacts": approved_artifacts,
    }


def _writeup_freeze_approved_asset_hash_rows(
    *,
    project_dir: Path,
    artifact_set_manifest: dict[str, Any],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for artifact in _as_list(artifact_set_manifest.get("approved_artifacts", [])):
        if not isinstance(artifact, dict):
            continue
        artifact_id = _as_text(artifact.get("artifact_id", ""))
        if not artifact_id:
            continue
        figure_path = _as_text(artifact.get("figure_path", ""))
        if figure_path:
            rows.append(
                {
                    "artifact_id": artifact_id,
                    "asset_key": "figure_path",
                    "relative_path": figure_path,
                    "sha256": _sha256_file((project_dir / figure_path).resolve()),
                }
            )
        for asset_key, relative_path in sorted(
            _as_dict(artifact.get("asset_paths", {})).items()
        ):
            normalized_path = _as_text(relative_path)
            if not normalized_path:
                continue
            rows.append(
                {
                    "artifact_id": artifact_id,
                    "asset_key": _as_text(asset_key),
                    "relative_path": normalized_path,
                    "sha256": _sha256_file((project_dir / normalized_path).resolve()),
                }
            )
    return rows


def _build_writeup_freeze_drift_prevention_anchor(
    *,
    artifact_set_manifest: dict[str, Any],
    frozen_source_sha256: dict[str, str],
    approved_asset_hash_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    base_anchor = {
        "approved_artifact_ids": [
            _as_text(item.get("artifact_id", ""))
            for item in _as_list(artifact_set_manifest.get("approved_artifacts", []))
            if isinstance(item, dict) and _as_text(item.get("artifact_id", ""))
        ],
        "artifact_set_sha256": _sha256_payload(artifact_set_manifest),
        "frozen_source_sha256": dict(frozen_source_sha256),
        "frozen_source_sha256_digest": _sha256_payload(frozen_source_sha256),
        "approved_asset_sha256_digest": _sha256_payload(approved_asset_hash_rows),
    }
    base_anchor["freeze_sha256"] = _sha256_payload(base_anchor)
    return base_anchor


def _validate_writeup_freeze_bundle_payload(
    payload: dict[str, Any],
    *,
    error_prefix: str,
) -> None:
    if _as_text(payload.get("schema_version", "")) != PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION:
        raise RuntimeError(f"{error_prefix}:schema_version")
    if _as_text(payload.get("subflow_id", "")) != WRITEUP_FREEZE_COMPAT_SUBFLOW_ID:
        raise RuntimeError(f"{error_prefix}:subflow_id")
    if (
        _normalize_string_list(payload.get("input_dependencies", []))
        != WRITEUP_FREEZE_INPUT_DEPENDENCIES
    ):
        raise RuntimeError(f"{error_prefix}:input_dependencies")
    if (
        _normalize_string_list(payload.get("expected_outputs", []))
        != WRITEUP_FREEZE_EXPECTED_OUTPUTS
    ):
        raise RuntimeError(f"{error_prefix}:expected_outputs")

    source_paths = _as_dict(payload.get("frozen_source_canonical_paths", {}))
    source_hashes = _as_dict(payload.get("frozen_source_sha256", {}))
    expected_source_keys = [item[0] for item in WRITEUP_FREEZE_SOURCE_PATH_KEYS]
    if list(source_paths.keys()) != expected_source_keys:
        raise RuntimeError(f"{error_prefix}:frozen_source_canonical_paths")
    if list(source_hashes.keys()) != expected_source_keys:
        raise RuntimeError(f"{error_prefix}:frozen_source_sha256")

    compatibility_paths = _as_dict(payload.get("compatibility_source_paths", {}))
    compatibility_hashes = _as_dict(payload.get("compatibility_source_sha256", {}))
    compatibility_status = _as_dict(payload.get("compatibility_source_status", {}))
    expected_compatibility_keys = [
        item[0] for item in WRITEUP_FREEZE_COMPATIBILITY_SOURCE_PATH_KEYS
    ]
    if list(compatibility_paths.keys()) != expected_compatibility_keys:
        raise RuntimeError(f"{error_prefix}:compatibility_source_paths")
    if list(compatibility_hashes.keys()) != expected_compatibility_keys:
        raise RuntimeError(f"{error_prefix}:compatibility_source_sha256")
    if list(compatibility_status.keys()) != expected_compatibility_keys:
        raise RuntimeError(f"{error_prefix}:compatibility_source_status")
    for source_key in expected_compatibility_keys:
        status = _as_text(compatibility_status.get(source_key, ""))
        source_hash = _as_text(compatibility_hashes.get(source_key, ""))
        if status == "materialized" and not source_hash:
            raise RuntimeError(
                f"{error_prefix}:compatibility_source_sha256:{source_key}"
            )
        if status == "not_materialized" and source_hash:
            raise RuntimeError(
                f"{error_prefix}:compatibility_source_sha256:{source_key}"
            )
        if status not in {"materialized", "not_materialized"}:
            raise RuntimeError(
                f"{error_prefix}:compatibility_source_status:{source_key}"
            )

    artifact_set_manifest = _as_dict(payload.get("artifact_set_manifest", {}))
    approved_artifacts = [
        item
        for item in _as_list(artifact_set_manifest.get("approved_artifacts", []))
        if isinstance(item, dict)
    ]
    approved_count = int(artifact_set_manifest.get("approved_artifact_count", 0) or 0)
    if approved_count != len(approved_artifacts):
        raise RuntimeError(f"{error_prefix}:approved_artifact_count")
    if approved_count <= 0:
        raise RuntimeError(f"{error_prefix}:approved_artifact_count_empty")

    derived_lists = {
        "approved_main_figure_ids": [
            _as_text(row.get("artifact_id", ""))
            for row in approved_artifacts
            if _as_text(row.get("artifact_kind", "")).lower() == "figure"
            and _as_text(row.get("role", "")).lower() == "main"
        ],
        "approved_appendix_figure_ids": [
            _as_text(row.get("artifact_id", ""))
            for row in approved_artifacts
            if _as_text(row.get("artifact_kind", "")).lower() == "figure"
            and _as_text(row.get("role", "")).lower() == "appendix"
        ],
        "approved_main_table_ids": [
            _as_text(row.get("artifact_id", ""))
            for row in approved_artifacts
            if _as_text(row.get("artifact_kind", "")).lower() == "table"
            and _as_text(row.get("role", "")).lower() == "main"
        ],
        "approved_appendix_table_ids": [
            _as_text(row.get("artifact_id", ""))
            for row in approved_artifacts
            if _as_text(row.get("artifact_kind", "")).lower() == "table"
            and _as_text(row.get("role", "")).lower() == "appendix"
        ],
    }
    for field_name, expected_value in derived_lists.items():
        if (
            _normalize_string_list(artifact_set_manifest.get(field_name, []))
            != expected_value
        ):
            raise RuntimeError(f"{error_prefix}:{field_name}")

    approved_asset_hash_rows = [
        item
        for item in _as_list(payload.get("approved_asset_hash_rows", []))
        if isinstance(item, dict)
    ]
    if not approved_asset_hash_rows:
        raise RuntimeError(f"{error_prefix}:approved_asset_hash_rows")
    drift_prevention_anchor = _as_dict(payload.get("drift_prevention_anchor", {}))
    if not drift_prevention_anchor:
        raise RuntimeError(f"{error_prefix}:drift_prevention_anchor")
    if not _as_text(drift_prevention_anchor.get("freeze_sha256", "")):
        raise RuntimeError(f"{error_prefix}:freeze_sha256")


def _validate_writeup_freeze_paper_figure_data_artifact_plan_lineage(
    *,
    artifact_plan_payload: dict[str, Any],
    paper_figure_data_payload: dict[str, Any],
    error_prefix: str,
) -> None:
    current_artifact_plan_schema_version = _as_text(
        artifact_plan_payload.get("schema_version", "")
    )
    frozen_artifact_plan_schema_version = _as_text(
        paper_figure_data_payload.get("artifact_plan_schema_version", "")
    )
    if frozen_artifact_plan_schema_version != current_artifact_plan_schema_version:
        raise RuntimeError(f"{error_prefix}_schema_version_mismatch")
    current_artifact_plan_sha256 = _sha256_payload(artifact_plan_payload)
    if (
        _as_text(paper_figure_data_payload.get("artifact_plan_sha256", ""))
        != current_artifact_plan_sha256
    ):
        raise RuntimeError(f"{error_prefix}_sha_mismatch")


def _validate_writeup_freeze_bundle_against_current_inputs(
    *,
    paths: dict[str, Path],
    artifact_plan_payload: dict[str, Any],
    paper_figure_data_payload: dict[str, Any],
    artifact_visual_qa_payload: dict[str, Any],
    bundle_payload: dict[str, Any],
    error_prefix: str,
) -> None:
    _validate_writeup_freeze_bundle_payload(
        bundle_payload,
        error_prefix=f"{error_prefix}_contract_invalid",
    )
    validate_artifact_plan_payload(
        artifact_plan_payload,
        error_prefix=f"{error_prefix}_artifact_plan_invalid",
    )
    _validate_writeup_freeze_paper_figure_data_artifact_plan_lineage(
        artifact_plan_payload=artifact_plan_payload,
        paper_figure_data_payload=paper_figure_data_payload,
        error_prefix=f"{error_prefix}_paper_figure_data_artifact_plan",
    )
    validate_artifact_visual_qa_against_paper_figure_data(
        paper_figure_data_payload=paper_figure_data_payload,
        artifact_visual_qa_payload=artifact_visual_qa_payload,
        error_prefix=f"{error_prefix}_artifact_visual_qa_invalid",
    )
    validate_artifact_visual_qa_assets(
        project_dir=Path(paths["project_dir"]),
        artifact_visual_qa_payload=artifact_visual_qa_payload,
        error_prefix=f"{error_prefix}_artifact_visual_asset_invalid",
    )

    expected_source_paths = _writeup_freeze_source_canonical_paths(paths)
    frozen_source_paths = _as_dict(bundle_payload.get("frozen_source_canonical_paths", {}))
    for source_key, expected_path in expected_source_paths.items():
        if _as_text(frozen_source_paths.get(source_key, "")) != expected_path:
            raise RuntimeError(f"{error_prefix}_source_path_mismatch:{source_key}")

    expected_source_hashes = _writeup_freeze_source_sha256(paths)
    frozen_source_hashes = _as_dict(bundle_payload.get("frozen_source_sha256", {}))
    for source_key, expected_sha in expected_source_hashes.items():
        if _as_text(frozen_source_hashes.get(source_key, "")) != expected_sha:
            raise RuntimeError(f"{error_prefix}_source_sha_mismatch:{source_key}")

    expected_compatibility_paths = _writeup_freeze_compatibility_source_paths(paths)
    compatibility_source_paths = _as_dict(
        bundle_payload.get("compatibility_source_paths", {})
    )
    for source_key, expected_path in expected_compatibility_paths.items():
        if _as_text(compatibility_source_paths.get(source_key, "")) != expected_path:
            raise RuntimeError(
                f"{error_prefix}_compatibility_source_path_mismatch:{source_key}"
            )

    expected_compatibility_hashes = _writeup_freeze_compatibility_source_sha256(paths)
    compatibility_source_hashes = _as_dict(
        bundle_payload.get("compatibility_source_sha256", {})
    )
    for source_key, expected_sha in expected_compatibility_hashes.items():
        if _as_text(compatibility_source_hashes.get(source_key, "")) != expected_sha:
            raise RuntimeError(
                f"{error_prefix}_compatibility_source_sha_mismatch:{source_key}"
            )

    expected_artifact_set_manifest = _build_writeup_freeze_artifact_set_manifest(
        artifact_visual_qa_payload
    )
    if (
        _as_dict(bundle_payload.get("artifact_set_manifest", {}))
        != expected_artifact_set_manifest
    ):
        raise RuntimeError(f"{error_prefix}_artifact_set_manifest_mismatch")
    expected_asset_hash_rows = _writeup_freeze_approved_asset_hash_rows(
        project_dir=Path(paths["project_dir"]),
        artifact_set_manifest=expected_artifact_set_manifest,
    )
    if (
        _as_list(bundle_payload.get("approved_asset_hash_rows", []))
        != expected_asset_hash_rows
    ):
        raise RuntimeError(f"{error_prefix}_approved_asset_hash_rows_mismatch")
    expected_anchor = _build_writeup_freeze_drift_prevention_anchor(
        artifact_set_manifest=expected_artifact_set_manifest,
        frozen_source_sha256=expected_source_hashes,
        approved_asset_hash_rows=expected_asset_hash_rows,
    )
    if _as_dict(bundle_payload.get("drift_prevention_anchor", {})) != expected_anchor:
        raise RuntimeError(f"{error_prefix}_drift_anchor_mismatch")


def validate_writeup_input_freeze_bundle_against_current_inputs(
    *,
    paths: dict[str, Path],
    artifact_plan_payload: dict[str, Any],
    paper_figure_data_payload: dict[str, Any],
    artifact_visual_qa_payload: dict[str, Any],
    bundle_payload: dict[str, Any],
    error_prefix: str,
) -> None:
    _validate_writeup_freeze_bundle_against_current_inputs(
        paths=paths,
        artifact_plan_payload=artifact_plan_payload,
        paper_figure_data_payload=paper_figure_data_payload,
        artifact_visual_qa_payload=artifact_visual_qa_payload,
        bundle_payload=bundle_payload,
        error_prefix=error_prefix,
    )


def _writeup_freeze_business_subflow_ids_through(last_subflow_id: str) -> list[str]:
    ordered: list[str] = []
    for spec in WRITEUP_FREEZE_MANIFEST_STATUS_SPECS:
        subflow_id = _as_text(spec.get("subflow_id", ""))
        if not subflow_id:
            continue
        ordered.append(subflow_id)
        if subflow_id == last_subflow_id:
            break
    return ordered


_WRITEUP_FREEZE_COMPATIBILITY_BUNDLE_KEYS = frozenset(
    {
        "artifact_planning_bundle_path",
        "plot_bundle_path",
        "hash_refresh_bundle_path",
    }
)


def _writeup_freeze_bundle_paths_from_specs(paths: dict[str, Path]) -> dict[str, str]:
    bundle_keys: list[str] = []
    for spec in WRITEUP_FREEZE_MANIFEST_STATUS_SPECS:
        bundle_key = _as_text(spec.get("bundle_key", ""))
        if bundle_key and bundle_key not in bundle_keys:
            bundle_keys.append(bundle_key)
        for auxiliary_key in _as_list(spec.get("auxiliary_bundle_keys", [])):
            normalized_key = _as_text(auxiliary_key)
            if normalized_key and normalized_key not in bundle_keys:
                bundle_keys.append(normalized_key)
    return {
        key: str(paths[key])
        for key in bundle_keys
        if key in paths and key not in _WRITEUP_FREEZE_COMPATIBILITY_BUNDLE_KEYS
    }


def _writeup_freeze_compatibility_bundle_paths(paths: dict[str, Path]) -> dict[str, str]:
    return {
        key: str(paths[key])
        for key in sorted(_WRITEUP_FREEZE_COMPATIBILITY_BUNDLE_KEYS)
        if key in paths
    }


def _writeup_freeze_artifact_preparation_outputs(paths: dict[str, Path]) -> dict[str, str]:
    return {
        "artifact_plan_path": str(paths["artifact_plan_path"]),
        "paper_figure_data_path": str(paths["paper_figure_data_path"]),
        "figure_manifest_path": str(paths["figure_manifest_path"]),
        "figure_review_path": str(paths["figure_review_path"]),
        "artifact_visual_qa_path": str(paths["artifact_visual_qa_path"]),
        "figure_cards_manifest_path": str(paths["figure_cards_manifest_path"]),
        "artifact_preparation_bundle_path": str(paths["artifact_preparation_bundle_path"]),
    }


def _writeup_freeze_artifact_planning_compatibility_outputs(
    paths: dict[str, Path],
) -> dict[str, Any]:
    return {
        "field_role": "compatibility_pointer",
        "canonical_manifest_field": "artifact_preparation_outputs",
        "canonical_owner_subflow_id": "artifact_preparation",
        "canonical_owner_output_key": "artifact_plan",
        "compatibility_status": "temporary_legacy_artifact_plan_pointer",
        "removal_condition": (
            "Remove after downstream callers consume artifact_preparation_outputs "
            "and artifact_preparation_bundle.json directly."
        ),
        "paper_package_artifact_plan_path": str(paths["paper_package_artifact_plan_path"]),
        "artifact_plan_path": str(paths["artifact_plan_path"]),
    }


def _writeup_freeze_plotting_compatibility_outputs(
    paths: dict[str, Path],
) -> dict[str, Any]:
    return {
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
    }


def _writeup_freeze_legacy_alias_outputs(paths: dict[str, Path]) -> dict[str, Any]:
    return {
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
    }


def _writeup_freeze_hash_refresh_compatibility_outputs(
    *,
    paths: dict[str, Path],
    approved_artifact_count: int,
    freeze_sha256: str,
) -> dict[str, Any]:
    return {
        "field_role": "compatibility_pointer",
        "canonical_manifest_field": "writeup_input_materialization_freeze",
        "hash_refresh_bundle_path": str(paths["hash_refresh_bundle_path"]),
        "approved_artifact_count": int(approved_artifact_count or 0),
        "freeze_sha256": _as_text(freeze_sha256),
        "canonical_owner_subflow_id": "writeup_input_materialization",
        "canonical_owner_output_key": "freeze_metadata",
        "compatibility_status": "temporary_hash_refresh_manifest_pointer",
        "removal_condition": (
            "Remove after downstream callers consume writeup_input_materialization "
            "freeze metadata directly."
        ),
    }


def _writeup_freeze_compatibility_bundle_policy(
    compatibility_bundle_paths: dict[str, str],
) -> dict[str, Any]:
    return {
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
    }


def _build_writeup_freeze_manifest_payload(
    *,
    paths: dict[str, Path],
    approved_artifact_count: int,
    freeze_sha256: str,
) -> dict[str, Any]:
    existing_manifest = _read_json(Path(paths["manifest_path"]))
    stage_request = _read_json(Path(paths["request_path"]))
    compatibility_artifact_planning_outputs = (
        _writeup_freeze_artifact_planning_compatibility_outputs(paths)
    )
    compatibility_legacy_alias_outputs = _writeup_freeze_legacy_alias_outputs(paths)
    compatibility_plotting_outputs = _writeup_freeze_plotting_compatibility_outputs(paths)
    compatibility_hash_refresh_outputs = _writeup_freeze_hash_refresh_compatibility_outputs(
        paths=paths,
        approved_artifact_count=approved_artifact_count,
        freeze_sha256=freeze_sha256,
    )
    payload = existing_manifest if existing_manifest else {
        "schema_version": PAPER_STAGE_V2_MANIFEST_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "experiment_id": _as_text(stage_request.get("experiment_id", "")),
        "project_dir": str(paths["project_dir"]),
        "paper_path": str(paths["paper_path"]),
        "pdf_path": str(paths["pdf_path"]) if Path(paths["pdf_path"]).exists() else "",
        "status_path": str(paths["status_path"]),
        "io_contract_path": str(paths["io_contract_path"]),
        "paper_package_outputs": {
            "paper_package_manifest_path": str(paths["paper_package_manifest_path"]),
            "paper_package_registry_path": str(paths["paper_package_registry_path"]),
            "paper_package_claim_graph_path": str(paths["paper_package_claim_graph_path"]),
        },
        "artifact_preparation_outputs": _writeup_freeze_artifact_preparation_outputs(
            paths
        ),
        "compatibility_artifact_planning_outputs": compatibility_artifact_planning_outputs,
        "artifact_planning_outputs": compatibility_artifact_planning_outputs,
        "compatibility_legacy_alias_outputs": compatibility_legacy_alias_outputs,
        "legacy_alias_outputs": compatibility_legacy_alias_outputs,
        "compatibility_plotting_outputs": compatibility_plotting_outputs,
        "plotting_outputs": compatibility_plotting_outputs,
        "bundle_paths": _writeup_freeze_bundle_paths_from_specs(paths),
        "compatibility_bundle_paths": _writeup_freeze_compatibility_bundle_paths(paths),
        "compatibility_bundle_policy": _writeup_freeze_compatibility_bundle_policy(
            _writeup_freeze_compatibility_bundle_paths(paths)
        ),
    }
    payload["schema_version"] = PAPER_STAGE_V2_MANIFEST_SCHEMA_VERSION
    payload["paper_stage_impl"] = PAPER_STAGE_V2_IMPL
    payload["experiment_id"] = _as_text(
        payload.get("experiment_id", stage_request.get("experiment_id", ""))
    )
    payload["project_dir"] = str(paths["project_dir"])
    payload["paper_path"] = str(payload.get("paper_path", str(paths["paper_path"])))
    payload["pdf_path"] = (
        str(paths["pdf_path"])
        if Path(paths["pdf_path"]).exists()
        else _as_text(payload.get("pdf_path", ""))
    )
    payload["status_path"] = str(paths["status_path"])
    payload["io_contract_path"] = str(paths["io_contract_path"])
    payload["bundle_paths"] = _writeup_freeze_bundle_paths_from_specs(paths)
    compatibility_bundle_paths = _writeup_freeze_compatibility_bundle_paths(paths)
    payload["compatibility_bundle_paths"] = compatibility_bundle_paths
    payload["compatibility_bundle_policy"] = _writeup_freeze_compatibility_bundle_policy(
        compatibility_bundle_paths
    )
    payload["artifact_preparation_outputs"] = _writeup_freeze_artifact_preparation_outputs(
        paths
    )
    payload["compatibility_artifact_planning_outputs"] = (
        compatibility_artifact_planning_outputs
    )
    payload["artifact_planning_outputs"] = compatibility_artifact_planning_outputs
    payload["compatibility_legacy_alias_outputs"] = compatibility_legacy_alias_outputs
    payload["legacy_alias_outputs"] = compatibility_legacy_alias_outputs
    payload["compatibility_plotting_outputs"] = compatibility_plotting_outputs
    payload["plotting_outputs"] = compatibility_plotting_outputs

    existing_ids = [
        _as_text(item)
        for item in _as_list(payload.get("implemented_subflows", []))
        if _as_text(item)
    ]
    merged_ids: list[str] = []
    for subflow_id in existing_ids:
        if subflow_id and subflow_id not in merged_ids:
            merged_ids.append(subflow_id)
    payload["implemented_subflows"] = merged_ids
    payload["implemented"] = False
    if not _as_text(payload.get("status", "")):
        payload["status"] = "partial_development"
    if not _as_text(payload.get("paper_source_mode", "")):
        payload["paper_source_mode"] = "v2_scaffold"
    notes = [
        _as_text(note)
        for note in _as_list(payload.get("notes", []))
        if _as_text(note)
    ]
    freeze_note = (
        "The visual-QA-cleared artifact set is frozen explicitly inside "
        "writeup_input_materialization before planner input materialization."
    )
    if freeze_note not in notes:
        notes.append(freeze_note)
    payload["notes"] = notes
    writeup_freeze_manifest = {
        "source": WRITEUP_FREEZE_CANONICAL_OWNER_SUBFLOW_ID,
        "approved_artifact_count": int(approved_artifact_count or 0),
        "freeze_sha256": _as_text(freeze_sha256),
        "canonical_owner_subflow_id": WRITEUP_FREEZE_CANONICAL_OWNER_SUBFLOW_ID,
        "canonical_owner_output_key": WRITEUP_FREEZE_CANONICAL_OWNER_OUTPUT_KEY,
        "canonical_freeze_builder_entrypoint": "build_writeup_input_freeze_payloads",
        "compatibility_owner_subflow_id": WRITEUP_FREEZE_COMPAT_SUBFLOW_ID,
        "compatibility_helper_entrypoint": "run_route_plot_hash_refresh",
        "compatibility_hash_refresh_bundle_json": str(
            paths["hash_refresh_bundle_path"]
        ),
    }
    payload["writeup_input_materialization_freeze"] = writeup_freeze_manifest
    payload["compatibility_hash_refresh_outputs"] = compatibility_hash_refresh_outputs
    payload["hash_refresh_outputs"] = compatibility_hash_refresh_outputs
    return payload


def _load_required_inputs(
    paths: dict[str, Path],
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
]:
    required_inputs = [
        (
            "paper_package_manifest_json",
            Path(paths["paper_package_manifest_path"]),
            PAPER_PACKAGE_MANIFEST_SCHEMA_VERSION,
        ),
        (
            "paper_package_registry_json",
            Path(paths["paper_package_registry_path"]),
            PAPER_PACKAGE_REGISTRY_SCHEMA_VERSION,
        ),
        (
            "paper_package_claim_graph_json",
            Path(paths["paper_package_claim_graph_path"]),
            PAPER_PACKAGE_CLAIM_GRAPH_SCHEMA_VERSION,
        ),
        (
            "artifact_plan_json",
            Path(paths["artifact_plan_path"]),
            PAPER_PACKAGE_ARTIFACT_PLAN_SCHEMA_VERSION,
        ),
        (
            "paper_figure_data_json",
            Path(paths["paper_figure_data_path"]),
            PAPER_FIGURE_DATA_SCHEMA_VERSION,
        ),
        (
            "figure_manifest_json",
            Path(paths["figure_manifest_path"]),
            "scientific_plotting_manifest_v1",
        ),
        (
            "figure_review_json",
            Path(paths["figure_review_path"]),
            "paper_figure_review_v1",
        ),
        (
            "artifact_visual_qa_json",
            Path(paths["artifact_visual_qa_path"]),
            PAPER_STAGE_V2_ARTIFACT_VISUAL_QA_SCHEMA_VERSION,
        ),
        (
            "figure_cards_manifest_json",
            Path(paths["figure_cards_manifest_path"]),
            FIGURE_CARDS_MANIFEST_SCHEMA_VERSION,
        ),
    ]
    loaded: dict[str, dict[str, Any]] = {}
    for label, path, expected_schema in required_inputs:
        payload = _read_json(path)
        if not payload:
            raise RuntimeError(f"missing_or_invalid_required_writeup_input: {label}")
        if _as_text(payload.get("schema_version", "")) != expected_schema:
            raise RuntimeError(
                "required_writeup_input_schema_mismatch: "
                f"{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
            )
        loaded[label] = payload
    validate_artifact_plan_payload(
        loaded["artifact_plan_json"],
        error_prefix="artifact_plan_contract_invalid",
    )
    validate_artifact_visual_qa_payload(
        loaded["artifact_visual_qa_json"],
        error_prefix="artifact_visual_qa_contract_invalid",
    )
    return (
        loaded["paper_package_manifest_json"],
        loaded["paper_package_registry_json"],
        loaded["paper_package_claim_graph_json"],
        loaded["artifact_plan_json"],
        loaded["paper_figure_data_json"],
        loaded["artifact_visual_qa_json"],
        loaded["figure_cards_manifest_json"],
    )


def _load_required_governance_inputs(
    paths: dict[str, Path],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    required_inputs = [
        (
            "submission_readiness_contract_json",
            Path(paths["submission_readiness_contract_path"]),
            PAPER_STAGE_V2_SUBMISSION_READINESS_CONTRACT_SCHEMA_VERSION,
        ),
        (
            "reference_exemplar_profile_json",
            Path(paths["reference_exemplar_profile_path"]),
            PAPER_STAGE_V2_REFERENCE_EXEMPLAR_PROFILE_SCHEMA_VERSION,
        ),
        (
            "paper_stage_policy_json",
            Path(paths["paper_stage_policy_path"]),
            PAPER_STAGE_V2_PAPER_STAGE_POLICY_SCHEMA_VERSION,
        ),
        (
            "venue_profile_json",
            Path(paths["venue_profile_path"]),
            PAPER_STAGE_V2_VENUE_PROFILE_SCHEMA_VERSION,
        ),
    ]
    loaded: dict[str, dict[str, Any]] = {}
    for label, path, expected_schema in required_inputs:
        payload = _read_json(path)
        if not payload:
            raise RuntimeError(f"missing_or_invalid_required_writeup_input: {label}")
        if _as_text(payload.get("schema_version", "")) != expected_schema:
            raise RuntimeError(
                "required_writeup_input_schema_mismatch: "
                f"{label}:{_as_text(payload.get('schema_version', '')) or 'missing'}"
            )
        loaded[label] = payload
    governance_payloads = (
        loaded["submission_readiness_contract_json"],
        loaded["reference_exemplar_profile_json"],
        loaded["paper_stage_policy_json"],
        loaded["venue_profile_json"],
    )
    validate_governance_freeze_payloads(
        {
            "submission_readiness_contract": governance_payloads[0],
            "reference_exemplar_profile": governance_payloads[1],
            "paper_stage_policy": governance_payloads[2],
            "venue_profile": governance_payloads[3],
        }
    )
    return governance_payloads


def _page_constraints_payload(
    *,
    submission_readiness_contract: dict[str, Any],
    venue_profile: dict[str, Any],
) -> dict[str, Any]:
    return {
        "page_limit": int(venue_profile.get("default_page_limit", 0) or 0),
        "main_text_page_target": int(
            submission_readiness_contract.get("main_text_page_target", 0) or 0
        ),
        "main_text_page_policy": _as_text(
            submission_readiness_contract.get("main_text_page_policy", "exact"),
            default="exact",
        ).lower()
        or "exact",
        "main_text_page_constraint": "hard",
    }


def _governance_summary_payload(
    *,
    submission_readiness_contract: dict[str, Any],
    reference_exemplar_profile: dict[str, Any],
    paper_stage_policy: dict[str, Any],
    venue_profile: dict[str, Any],
) -> dict[str, Any]:
    return build_governance_summary_payload(
        submission_readiness_contract=submission_readiness_contract,
        reference_exemplar_profile=reference_exemplar_profile,
        paper_stage_policy=paper_stage_policy,
        venue_profile=venue_profile,
    )


def _key_findings(registry: dict[str, Any]) -> list[str]:
    findings: list[str] = []
    for item in _as_list(registry.get("evidence_items", [])):
        if not isinstance(item, dict) or item.get("evidence_type") != "key_finding":
            continue
        finding = _as_text(_as_dict(item.get("payload", {})).get("text", "")) or _as_text(
            item.get("value", "")
        )
        if finding and finding not in findings:
            findings.append(finding)
    return findings


def _citation_candidate_metadata_pool(
    paper_package_manifest: dict[str, Any],
    registry: dict[str, Any],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for source_label, payload in (
        ("paper_package_manifest", paper_package_manifest),
        ("paper_package_registry", registry),
    ):
        for index, item in enumerate(
            _as_list(_as_dict(payload).get("citation_candidate_metadata_pool", []))
        ):
            if not isinstance(item, dict):
                continue
            row = _as_dict(item)
            if not _as_text(row.get("source_pointer", "")):
                row["source_pointer"] = (
                    f"{source_label}.citation_candidate_metadata_pool[{index}]"
                )
            if not _as_text(row.get("source_priority", "")):
                row["source_priority"] = source_label
            digest = _sha256_payload(row)
            if digest in seen:
                continue
            seen.add(digest)
            rows.append(row)
    return rows


def _ranked_numeric_metrics(
    registry: dict[str, Any],
    paper_figure_data: dict[str, Any],
) -> list[dict[str, Any]]:
    paired_rows: list[dict[str, Any]] = []
    for row in _as_list(paper_figure_data.get("variant_metric_rows", [])):
        if not isinstance(row, dict):
            continue
        paired_rows.append(
            {
                "metric_name": _as_text(row.get("metric_name", "")),
                "label": _as_text(row.get("label", "")),
                "baseline_value": row.get("baseline_value"),
                "model_value": row.get("model_value"),
                "delta": row.get("delta"),
                "unit": _as_text(row.get("unit", "")),
                "objective_direction": _as_text(row.get("objective_direction", "")),
                "evidence_id": _as_text(row.get("evidence_id", "")),
            }
        )
    if paired_rows:
        paired_rows.sort(
            key=lambda row: abs(float(row.get("delta", 0.0) or 0.0)),
            reverse=True,
        )
        return paired_rows[:8]

    metrics: list[dict[str, Any]] = []
    for item in _as_list(registry.get("evidence_items", [])):
        if not isinstance(item, dict) or item.get("evidence_type") != "final_metric":
            continue
        payload = _as_dict(item.get("payload", {}))
        metrics.append(
            {
                "metric_name": _as_text(payload.get("metric_name", "")),
                "value": item.get("value"),
                "source_priority": _as_text(item.get("source_priority", "")),
                "baseline_tag": _as_text(item.get("baseline_tag", "")),
                "evidence_id": _as_text(item.get("evidence_id", "")),
            }
        )
    return metrics[:8]


def _planning_summary(
    artifact_plan: dict[str, Any],
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
) -> dict[str, Any]:
    units = [item for item in _as_list(artifact_plan.get("planning_units", [])) if isinstance(item, dict)]
    section_counts = Counter(
        _as_text(item.get("target_section", "")) or "unassigned" for item in units
    )
    kind_counts = Counter(_as_text(item.get("unit_kind", "")) or "unknown" for item in units)
    return {
        "planning_unit_count": len(units),
        "target_section_counts": dict(section_counts),
        "unit_kind_counts": dict(kind_counts),
        "approved_main_figure_count": int(figure_inventory.get("approved_main_figure_count", 0) or 0),
        "approved_appendix_figure_count": len(_as_list(figure_inventory.get("appendix_figures", []))),
        "approved_main_table_count": int(table_inventory.get("approved_main_table_count", 0) or 0),
        "approved_appendix_table_count": len(_as_list(table_inventory.get("appendix_tables", []))),
    }


def _evidence_stance(paper_package_manifest: dict[str, Any]) -> str:
    if _as_list(paper_package_manifest.get("gaps", [])):
        return "partial_evidence_package"
    return "grounded_evidence_package"


def _normalize_approved_figure_cards(
    figure_cards_manifest: dict[str, Any],
    artifact_visual_qa: dict[str, Any],
) -> list[dict[str, Any]]:
    card_lookup = {
        _as_text(item.get("figure_id", "")): item
        for item in _as_list(figure_cards_manifest.get("figure_cards", []))
        if isinstance(item, dict) and _as_text(item.get("figure_id", ""))
    }
    approved_cards: list[dict[str, Any]] = []
    for qa_row in _as_list(artifact_visual_qa.get("visual_artifacts", [])):
        if not isinstance(qa_row, dict):
            continue
        if not bool(qa_row.get("approved", False)):
            continue
        figure_id = _as_text(qa_row.get("artifact_id", ""))
        if not figure_id:
            continue
        item = _as_dict(card_lookup.get(figure_id, {}))
        if not item:
            raise RuntimeError(f"artifact_visual_qa_card_missing:{figure_id}")
        review_status = _as_text(qa_row.get("review_status", ""))
        if not review_status.startswith("approved"):
            raise RuntimeError(f"artifact_visual_qa_approved_row_status_invalid:{figure_id}")
        expected_figure_type = (
            "appendix"
            if _as_text(qa_row.get("role", "")).lower() == "appendix"
            else "main"
        )
        if _as_text(item.get("figure_type", "")).lower() != expected_figure_type:
            raise RuntimeError(f"artifact_visual_qa_card_role_mismatch:{figure_id}")
        if _artifact_kind(item) != _artifact_kind(qa_row):
            raise RuntimeError(f"artifact_visual_qa_card_artifact_kind_mismatch:{figure_id}")
        section_key = _as_text(qa_row.get("section_key", ""))
        if section_key and section_key not in _normalize_string_list(
            item.get("allowed_locations", [])
        ):
            raise RuntimeError(f"artifact_visual_qa_card_section_mismatch:{figure_id}")
        if _normalize_string_list(item.get("allowed_claim_ids", [])) != _normalize_string_list(
            qa_row.get("claim_ids", [])
        ):
            raise RuntimeError(f"artifact_visual_qa_card_claim_ids_mismatch:{figure_id}")
        if _normalize_string_list(item.get("data_source_ids", [])) != _normalize_string_list(
            qa_row.get("data_source_ids", [])
        ):
            raise RuntimeError(f"artifact_visual_qa_card_data_source_ids_mismatch:{figure_id}")
        if _as_dict(item.get("planner_decisions", {})) != _as_dict(
            qa_row.get("planner_decisions", {})
        ):
            raise RuntimeError(
                f"artifact_visual_qa_card_planner_decisions_mismatch:{figure_id}"
            )
        if _as_dict(item.get("render_contract", {})) != _as_dict(
            qa_row.get("render_contract", {})
        ):
            raise RuntimeError(
                f"artifact_visual_qa_card_render_contract_mismatch:{figure_id}"
            )
        figure_path = _as_text(qa_row.get("figure_path", "")) or _as_text(
            item.get("figure_path", "")
        )
        if _as_text(item.get("figure_path", "")) and figure_path != _as_text(
            item.get("figure_path", "")
        ):
            raise RuntimeError(f"artifact_visual_qa_card_figure_path_mismatch:{figure_id}")
        asset_paths = _as_dict(qa_row.get("asset_paths", {})) or _as_dict(
            item.get("asset_paths", {})
        )
        if _as_dict(item.get("asset_paths", {})) and asset_paths != _as_dict(
            item.get("asset_paths", {})
        ):
            raise RuntimeError(f"artifact_visual_qa_card_asset_paths_mismatch:{figure_id}")
        approved_cards.append(
            {
                "figure_id": figure_id,
                "figure_type": expected_figure_type,
                "figure_path": figure_path,
                "allowed_locations": [section_key] if section_key else _normalize_string_list(
                    item.get("allowed_locations", [])
                ),
                "allowed_claim_ids": _normalize_string_list(qa_row.get("claim_ids", [])),
                "data_source_ids": _normalize_string_list(qa_row.get("data_source_ids", [])),
                "review_status": review_status,
                "caption_intent": _as_text(item.get("caption_intent", "")),
                "asset_paths": asset_paths,
                "canonical_asset_path": _as_text(
                    qa_row.get(
                        "canonical_asset_path",
                        item.get("canonical_asset_path", ""),
                    )
                ),
                "data_asset_path": _as_text(
                    qa_row.get("data_asset_path", item.get("data_asset_path", ""))
                ),
                "preview_asset_path": _as_text(
                    qa_row.get("preview_asset_path", item.get("preview_asset_path", ""))
                ),
                "editable_sidecar_path": _as_text(
                    qa_row.get(
                        "editable_sidecar_path",
                        item.get("editable_sidecar_path", ""),
                    )
                ),
                "asset_semantics": _as_dict(
                    qa_row.get("asset_semantics", item.get("asset_semantics", {}))
                ),
                "planner_decisions": _as_dict(
                    qa_row.get("planner_decisions", item.get("planner_decisions", {}))
                ),
                "render_contract": _as_dict(
                    qa_row.get("render_contract", item.get("render_contract", {}))
                ),
                "figure_source_mode": _as_text(item.get("figure_source_mode", "")),
                "artifact_kind": _artifact_kind(qa_row),
            }
        )
    return approved_cards


def _figure_basename(card: dict[str, Any]) -> str:
    canonical_asset_path = _as_text(card.get("canonical_asset_path", ""))
    if canonical_asset_path:
        return Path(canonical_asset_path).name
    figure_path = _as_text(card.get("figure_path", ""))
    if figure_path:
        return Path(figure_path).name
    asset_paths = _as_dict(card.get("asset_paths", {}))
    latex_path = _as_text(asset_paths.get("latex_path", ""))
    if latex_path and _artifact_kind(card) == "table":
        return Path(latex_path).name
    pdf_path = _as_text(asset_paths.get("pdf_path", ""))
    if pdf_path and _artifact_kind(card) == "figure":
        return Path(pdf_path).name
    png_path = _as_text(asset_paths.get("png_path", ""))
    if png_path:
        return Path(png_path).name
    return _as_text(card.get("figure_id", ""))


def _build_figure_inventory_payload(
    figure_cards_manifest: dict[str, Any],
    artifact_visual_qa: dict[str, Any],
) -> dict[str, Any]:
    approved_cards = _normalize_approved_figure_cards(
        figure_cards_manifest,
        artifact_visual_qa,
    )
    figure_cards = [card for card in approved_cards if _artifact_kind(card) == "figure"]
    main_figures = [
        _figure_basename(card)
        for card in figure_cards
        if _as_text(card.get("figure_type", "")) == "main"
    ]
    appendix_figures = [
        _figure_basename(card)
        for card in figure_cards
        if _as_text(card.get("figure_type", "")) == "appendix"
    ]
    return {
        "schema_version": PAPER_STAGE_V2_FIGURE_INVENTORY_SCHEMA_VERSION,
        "approved_main_figure_count": len(main_figures),
        "main_figures": main_figures,
        "appendix_figures": appendix_figures,
        "figure_cards": figure_cards,
    }


def _build_table_inventory_payload(
    figure_cards_manifest: dict[str, Any],
    artifact_visual_qa: dict[str, Any],
) -> dict[str, Any]:
    approved_cards = _normalize_approved_figure_cards(
        figure_cards_manifest,
        artifact_visual_qa,
    )
    table_cards = [card for card in approved_cards if _artifact_kind(card) == "table"]
    main_tables = [
        _figure_basename(card)
        for card in table_cards
        if _as_text(card.get("figure_type", "")) == "main"
    ]
    appendix_tables = [
        _figure_basename(card)
        for card in table_cards
        if _as_text(card.get("figure_type", "")) == "appendix"
    ]
    return {
        "schema_version": PAPER_STAGE_V2_TABLE_INVENTORY_SCHEMA_VERSION,
        "approved_main_table_count": len(main_tables),
        "main_tables": main_tables,
        "appendix_tables": appendix_tables,
        "table_cards": table_cards,
    }


def _sorted_matching_units(
    artifact_plan: dict[str, Any],
    *,
    claim_id: str = "",
    evidence_id: str = "",
) -> list[dict[str, Any]]:
    matches: list[tuple[tuple[int, int, int], dict[str, Any]]] = []
    for index, unit in enumerate(_as_list(artifact_plan.get("planning_units", []))):
        if not isinstance(unit, dict):
            continue
        claim_refs = _normalize_string_list(unit.get("claim_refs", []))
        evidence_refs = _normalize_string_list(unit.get("evidence_refs", []))
        if claim_id and claim_id not in claim_refs:
            continue
        if evidence_id and evidence_id not in evidence_refs:
            continue
        priority = int(unit.get("priority", 0) or 0)
        matches.append(
            (
                (
                    _placement_priority(unit),
                    -priority,
                    index,
                ),
                unit,
            )
        )
    return [unit for _, unit in sorted(matches, key=lambda item: item[0])]


def _linked_visual_ids(
    figure_cards: list[dict[str, Any]],
    claim_id: str,
    *,
    artifact_kind: str,
    figure_type: str,
) -> list[str]:
    ids: list[str] = []
    for card in figure_cards:
        if not isinstance(card, dict):
            continue
        if _as_text(card.get("figure_type", "")) != figure_type:
            continue
        if _artifact_kind(card) != artifact_kind:
            continue
        if claim_id not in _normalize_string_list(card.get("allowed_claim_ids", [])):
            continue
        figure_id = _as_text(card.get("figure_id", ""))
        if figure_id and figure_id not in ids:
            ids.append(figure_id)
    return ids


def _build_claim_index_payload(
    claim_graph: dict[str, Any],
    artifact_plan: dict[str, Any],
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
) -> dict[str, Any]:
    figure_cards = [
        item
        for item in _as_list(figure_inventory.get("figure_cards", []))
        if isinstance(item, dict)
    ]
    table_cards = [
        item
        for item in _as_list(table_inventory.get("table_cards", []))
        if isinstance(item, dict)
    ]
    claims: list[dict[str, Any]] = []
    for claim in _as_list(claim_graph.get("claims", [])):
        if not isinstance(claim, dict):
            continue
        claim_id = _as_text(claim.get("claim_id", ""))
        if not claim_id:
            continue
        matched_units = _sorted_matching_units(artifact_plan, claim_id=claim_id)
        recommended_section = "conclusion"
        if matched_units:
            recommended_section = _as_text(
                matched_units[0].get("target_section", "conclusion"),
                default="conclusion",
            )
        linked_main_figure_ids = _linked_visual_ids(
            figure_cards,
            claim_id,
            artifact_kind="figure",
            figure_type="main",
        )
        linked_appendix_figure_ids = _linked_visual_ids(
            figure_cards,
            claim_id,
            artifact_kind="figure",
            figure_type="appendix",
        )
        linked_main_table_ids = _linked_visual_ids(
            table_cards,
            claim_id,
            artifact_kind="table",
            figure_type="main",
        )
        linked_appendix_table_ids = _linked_visual_ids(
            table_cards,
            claim_id,
            artifact_kind="table",
            figure_type="appendix",
        )
        main_text_eligible = any(
            _placement_policy(unit) == "must_keep_main_text" for unit in matched_units
        ) or bool(linked_main_figure_ids or linked_main_table_ids)
        claims.append(
            {
                "claim_id": claim_id,
                "claim_text": _as_text(claim.get("claim_text", "")),
                "claim_type": _as_text(claim.get("claim_type", "")),
                "supporting_evidence_ids": _normalize_string_list(
                    claim.get("supporting_evidence_ids", [])
                ),
                "recommended_section": recommended_section,
                "main_text_eligible": bool(main_text_eligible),
                "linked_main_figure_ids": linked_main_figure_ids,
                "linked_appendix_figure_ids": linked_appendix_figure_ids,
                "linked_main_table_ids": linked_main_table_ids,
                "linked_appendix_table_ids": linked_appendix_table_ids,
            }
        )
    return {
        "schema_version": PAPER_STAGE_V2_CLAIM_INDEX_SCHEMA_VERSION,
        "claim_count": len(claims),
        "claims": claims,
    }


def _claim_sections_by_evidence(claim_index: dict[str, Any]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for claim in _as_list(claim_index.get("claims", [])):
        if not isinstance(claim, dict):
            continue
        section = _as_text(claim.get("recommended_section", ""))
        claim_id = _as_text(claim.get("claim_id", ""))
        if not claim_id:
            continue
        for evidence_id in _normalize_string_list(claim.get("supporting_evidence_ids", [])):
            if evidence_id not in result:
                result[evidence_id] = []
            if section and section not in result[evidence_id]:
                result[evidence_id].append(section)
    return result


def _claim_ids_by_evidence(claim_index: dict[str, Any]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for claim in _as_list(claim_index.get("claims", [])):
        if not isinstance(claim, dict):
            continue
        claim_id = _as_text(claim.get("claim_id", ""))
        if not claim_id:
            continue
        for evidence_id in _normalize_string_list(claim.get("supporting_evidence_ids", [])):
            if evidence_id not in result:
                result[evidence_id] = []
            if claim_id not in result[evidence_id]:
                result[evidence_id].append(claim_id)
    return result


def _fallback_sections_for_evidence(
    evidence_type: str,
    evidence_id: str,
    claim_sections_by_evidence: dict[str, list[str]],
) -> list[str]:
    if evidence_type == "paper_hypothesis":
        return ["methodology"]
    if evidence_type in {"final_metric", "ablation_row"}:
        return ["experiments"]
    if evidence_type in {"stage_metric", "stage_summary_row"}:
        return ["appendix"]
    if evidence_type == "parameter":
        return ["methodology"]
    if evidence_type == "key_finding":
        sections = claim_sections_by_evidence.get(evidence_id, [])
        return sections or ["conclusion"]
    return []


def _strength_tag(evidence_type: str) -> str:
    if evidence_type == "final_metric":
        return "primary"
    if evidence_type in {"paper_hypothesis", "ablation_row", "key_finding"}:
        return "supporting"
    if evidence_type in {"stage_metric", "stage_summary_row", "parameter"}:
        return "appendix_context"
    return "contextual"


def _strength_rank(strength_tag: str) -> int:
    return {
        "primary": 4,
        "supporting": 3,
        "appendix_context": 2,
        "contextual": 1,
    }.get(_as_text(strength_tag, "contextual"), 0)


def _is_scalar_value(value: Any) -> bool:
    return isinstance(value, (str, int, float, bool)) and value is not None


def _numeric_payload_value(value: Any) -> Any:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return int(text) if text.isdigit() else float(text)
        except ValueError:
            return None
    return None


def _resolved_evidence_metric_value(
    *,
    evidence_type: str,
    payload: dict[str, Any],
    value: Any,
) -> Any:
    if evidence_type in {"final_metric", "stage_metric"}:
        numeric_value = _numeric_payload_value(value)
        return numeric_value
    if evidence_type == "ablation_row":
        for field_name in ("delta", "metric_value", "variant_metric_value", "value"):
            numeric_value = _numeric_payload_value(payload.get(field_name))
            if numeric_value is not None:
                return numeric_value
    return None


def _resolved_evidence_metric_name(
    *,
    evidence_id: str,
    evidence_type: str,
    payload: dict[str, Any],
) -> str:
    metric_name = _as_text(payload.get("metric_name", ""))
    if metric_name:
        return metric_name
    if evidence_type in {"final_metric", "stage_metric"}:
        prefix = f"{evidence_type}_"
        if evidence_id.startswith(prefix):
            return evidence_id.removeprefix(prefix)
    return ""


def _resolved_numeric_payload(
    *,
    evidence_type: str,
    evidence_id: str,
    payload: dict[str, Any],
    value: Any,
) -> dict[str, Any]:
    value_payload = _as_dict(value)
    if value_payload:
        payload = {**value_payload, **payload}
    metric_name = _resolved_evidence_metric_name(
        evidence_id=evidence_id,
        evidence_type=evidence_type,
        payload=payload,
    )
    metric_value = _resolved_evidence_metric_value(
        evidence_type=evidence_type,
        payload=payload,
        value=value,
    )
    resolved: dict[str, Any] = {}
    if metric_name:
        resolved["metric_name"] = metric_name
    if metric_value is not None:
        resolved["metric_value"] = metric_value
    for field_name in (
        "baseline_metric_value",
        "variant_metric_value",
        "baseline_value",
        "model_value",
        "delta",
        "ca_rmsd_delta",
        "retrieval_coverage_mean",
        "target_count",
        "component",
        "dataset_id",
        "dataset_name",
        "panel_id",
        "baseline_variant",
        "variant",
        "unit",
        "objective_direction",
    ):
        field_value = payload.get(field_name)
        if _is_scalar_value(field_value):
            resolved[field_name] = field_value
    return resolved


def _resolved_numeric_summary(payload: dict[str, Any]) -> str:
    segments: list[str] = []
    metric_name = _as_text(payload.get("metric_name", ""))
    if metric_name and payload.get("metric_value") is not None:
        segments.append(f"{metric_name}={payload['metric_value']}")
    for field_name in (
        "delta",
        "baseline_metric_value",
        "variant_metric_value",
        "baseline_value",
        "model_value",
        "target_count",
        "retrieval_coverage_mean",
        "component",
        "dataset_name",
        "baseline_variant",
        "variant",
    ):
        field_value = payload.get(field_name)
        if field_value is None or field_value == "":
            continue
        segments.append(f"{field_name}={field_value}")
    return "; ".join(segments)


def _evidence_value_text(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return ""
    return _as_text(value)


def _planner_visible_evidence_fact_fields(
    *,
    item: dict[str, Any],
    evidence_id: str,
    evidence_type: str,
) -> dict[str, Any]:
    payload = _as_dict(item.get("payload", {}))
    value = item.get("value")
    resolved_payload = _resolved_numeric_payload(
        evidence_type=evidence_type,
        evidence_id=evidence_id,
        payload=payload,
        value=value,
    )
    fact_fields: dict[str, Any] = {
        "variant_tag": _as_text(item.get("variant_tag", "")),
        "baseline_tag": _as_text(item.get("baseline_tag", "")),
        "stage_name": _as_text(item.get("stage_name", "")),
        "quality_flags": _normalize_string_list(item.get("quality_flags", [])),
        "limitations": _normalize_string_list(item.get("limitations", [])),
    }
    metric_name = _as_text(resolved_payload.get("metric_name", ""))
    if metric_name:
        fact_fields["metric_name"] = metric_name
    if "metric_value" in resolved_payload:
        fact_fields["metric_value"] = resolved_payload["metric_value"]
        fact_fields["value_text"] = _evidence_value_text(resolved_payload["metric_value"])
    elif _is_scalar_value(value):
        fact_fields["value_text"] = _evidence_value_text(value)
    if resolved_payload:
        fact_fields["resolved_numeric_summary"] = _resolved_numeric_summary(resolved_payload)
        fact_fields["resolved_numeric_payload"] = resolved_payload
    return {
        key: field_value
        for key, field_value in fact_fields.items()
        if field_value not in ("", [], {})
    }


def _merge_planner_visible_evidence_fact_fields(
    existing: dict[str, Any],
    candidate: dict[str, Any],
) -> None:
    for field_name, field_value in candidate.items():
        if field_name in {"quality_flags", "limitations"}:
            existing[field_name] = _normalize_string_list(
                _as_list(existing.get(field_name, [])) + _as_list(field_value)
            )
            continue
        if field_name == "resolved_numeric_payload":
            existing_payload = _as_dict(existing.get(field_name, {}))
            if existing_payload:
                for payload_key, payload_value in _as_dict(field_value).items():
                    existing_payload.setdefault(payload_key, payload_value)
                existing[field_name] = existing_payload
            else:
                existing[field_name] = _as_dict(field_value)
            continue
        if field_name not in existing or existing.get(field_name) in ("", [], {}):
            existing[field_name] = field_value


def _build_evidence_index_payload(
    registry: dict[str, Any],
    claim_index: dict[str, Any],
    artifact_plan: dict[str, Any],
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
) -> dict[str, Any]:
    claim_ids_by_evidence = _claim_ids_by_evidence(claim_index)
    claim_sections_by_evidence = _claim_sections_by_evidence(claim_index)
    visual_cards = [
        item
        for item in (
            _as_list(figure_inventory.get("figure_cards", []))
            + _as_list(table_inventory.get("table_cards", []))
        )
        if isinstance(item, dict)
    ]
    rows_by_id: dict[str, dict[str, Any]] = {}
    ordered_ids: list[str] = []
    for item in _as_list(registry.get("evidence_items", [])):
        if not isinstance(item, dict):
            continue
        evidence_id = _as_text(item.get("evidence_id", ""))
        if not evidence_id:
            continue
        evidence_type = _as_text(item.get("evidence_type", ""))
        suggested_sections: list[str] = []
        for unit in _sorted_matching_units(artifact_plan, evidence_id=evidence_id):
            section = _as_text(unit.get("target_section", ""))
            if section and section not in suggested_sections:
                suggested_sections.append(section)
        for card in visual_cards:
            if evidence_id not in _normalize_string_list(card.get("data_source_ids", [])):
                continue
            for location in _normalize_string_list(card.get("allowed_locations", [])):
                if location and location not in suggested_sections:
                    suggested_sections.append(location)
        if not suggested_sections:
            suggested_sections.extend(
                _fallback_sections_for_evidence(
                    evidence_type,
                    evidence_id,
                    claim_sections_by_evidence,
                )
            )
        row_payload = {
            "evidence_id": evidence_id,
            "evidence_type": evidence_type,
            "source_priority": _as_text(item.get("source_priority", "")),
            "source_pointer": _as_text(item.get("source_pointer", "")),
            "source_file": _as_text(item.get("source_file", "")),
            "copied_source_path": _as_text(item.get("copied_source_path", "")),
            "claim_ids": claim_ids_by_evidence.get(evidence_id, []),
            "suggested_sections": suggested_sections,
            "strength_tag": _strength_tag(evidence_type),
        }
        row_payload.update(
            _planner_visible_evidence_fact_fields(
                item=item,
                evidence_id=evidence_id,
                evidence_type=evidence_type,
            )
        )
        existing = rows_by_id.get(evidence_id)
        if not isinstance(existing, dict):
            rows_by_id[evidence_id] = row_payload
            ordered_ids.append(evidence_id)
            continue
        existing["claim_ids"] = _normalize_string_list(
            _as_list(existing.get("claim_ids", [])) + _as_list(row_payload.get("claim_ids", []))
        )
        existing["suggested_sections"] = _normalize_string_list(
            _as_list(existing.get("suggested_sections", []))
            + _as_list(row_payload.get("suggested_sections", []))
        )
        if not _as_text(existing.get("source_priority", "")):
            existing["source_priority"] = row_payload["source_priority"]
        if not _as_text(existing.get("source_pointer", "")):
            existing["source_pointer"] = row_payload["source_pointer"]
        if not _as_text(existing.get("source_file", "")):
            existing["source_file"] = row_payload["source_file"]
        if not _as_text(existing.get("copied_source_path", "")):
            existing["copied_source_path"] = row_payload["copied_source_path"]
        if _strength_rank(row_payload["strength_tag"]) > _strength_rank(
            _as_text(existing.get("strength_tag", "contextual"))
        ):
            existing["strength_tag"] = row_payload["strength_tag"]
            existing["evidence_type"] = row_payload["evidence_type"]
        _merge_planner_visible_evidence_fact_fields(existing, row_payload)
    rows = [rows_by_id[evidence_id] for evidence_id in ordered_ids if evidence_id in rows_by_id]
    return {
        "schema_version": PAPER_STAGE_V2_EVIDENCE_INDEX_SCHEMA_VERSION,
        "evidence_count": len(rows),
        "evidence_rows": rows,
    }


def _build_paper_context_compact_payload(
    paper_package_manifest: dict[str, Any],
    registry: dict[str, Any],
    artifact_plan: dict[str, Any],
    paper_figure_data: dict[str, Any],
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
    governance_summary: dict[str, Any],
    page_constraints: dict[str, Any],
) -> dict[str, Any]:
    return {
        "schema_version": PAPER_STAGE_V2_PAPER_CONTEXT_COMPACT_SCHEMA_VERSION,
        "paper_title": _as_text(
            paper_figure_data.get("paper_title", ""),
            default=_as_text(paper_package_manifest.get("goal", ""), default="Paper Stage V2"),
        ),
        "goal": _as_text(paper_package_manifest.get("goal", "")),
        "domain": _as_text(
            paper_package_manifest.get("domain", ""),
            default=_as_text(paper_figure_data.get("domain", "unknown"), default="unknown"),
        ),
        "paper_facing_hypothesis_summary": _as_text(
            _as_dict(registry.get("paper_facing_hypothesis", {})).get("text", "")
        ),
        "evidence_stance": _evidence_stance(paper_package_manifest),
        "key_findings": _key_findings(registry),
        "ranked_numeric_metrics": _ranked_numeric_metrics(registry, paper_figure_data),
        "page_constraints": page_constraints,
        "governance_summary": governance_summary,
        "citation_candidate_metadata_pool": _citation_candidate_metadata_pool(
            paper_package_manifest,
            registry,
        ),
        "planning_summary": _planning_summary(
            artifact_plan,
            figure_inventory,
            table_inventory,
        ),
    }


def _build_reference_layout_profile_payload(
    *,
    repo_root: Path,
    reference_exemplar_profile: dict[str, Any],
) -> dict[str, Any]:
    reference_root_text = _as_text(reference_exemplar_profile.get("reference_root", ""))
    references_dir = (
        Path(reference_root_text)
        if reference_root_text
        else (repo_root / "references")
    )
    selected_exemplars = [
        _as_dict(item)
        for item in _as_list(reference_exemplar_profile.get("selected_exemplars", []))
        if isinstance(item, dict)
    ]
    reference_rows: list[dict[str, Any]] = []

    pdf_count = 0
    for exemplar in selected_exemplars[:8]:
        relative_path = _as_text(exemplar.get("relative_path", ""))
        filename = _as_text(exemplar.get("file_name", ""))
        extension = _as_text(exemplar.get("extension", "")).lower()
        if extension == ".pdf":
            pdf_count += 1
        exemplar_path = (
            (repo_root / relative_path).resolve()
            if relative_path
            else (references_dir / filename).resolve()
        )
        row = {
            "filename": filename or exemplar_path.name,
            "path": str(exemplar_path),
            "relative_path": relative_path,
            "extension": extension,
            "page_count": 0,
            "first_page_excerpt": "",
            "extraction_status": "metadata_only_frozen_profile",
        }
        reference_rows.append(row)

    return {
        "schema_version": PAPER_STAGE_V2_REFERENCE_LAYOUT_PROFILE_SCHEMA_VERSION,
        "source_dir": str(references_dir.resolve()),
        "reference_pdf_count": pdf_count,
        "reference_exemplar_count": len(selected_exemplars),
        "reference_profile_mode": _as_text(
            reference_exemplar_profile.get("profile_mode", "")
        ),
        "style_only": bool(reference_exemplar_profile.get("style_only", False)),
        "format_observations": [
            "Treat local reference PDFs as layout exemplars only.",
            "Favor dense proceedings-style main text with evidence-bearing figures and tables.",
            "Prefer expanding evidence-backed prose before changing figure scale when pages are short.",
        ],
        "reference_papers": reference_rows,
    }


def _build_section_source_summary(
    *,
    section_id: str,
    claim_rows: list[dict[str, Any]],
    evidence_rows: list[dict[str, Any]],
    figure_rows: list[dict[str, Any]],
    table_rows: list[dict[str, Any]],
) -> str:
    if not claim_rows and not evidence_rows and not figure_rows and not table_rows:
        empty_summary_by_section = {
            "abstract": "The abstract summarizes the paper's main claim, evaluation setting, and the limits of the evidence.",
            "introduction": "The introduction frames the research question and explains why the result matters.",
            "related_work": "Related Work positions the method against prior approaches and clarifies the gap this paper addresses.",
            "methodology": "Methodology describes the intervention, the training or retrieval setup, and the mechanism under test.",
            "experiments": "Experiments report the main comparison, the ablations, and the observed result pattern.",
            "conclusion": "The conclusion restates the supported takeaway and the limitations that remain.",
            "appendix": "The appendix holds reproducibility details and supporting diagnostics.",
        }
        return empty_summary_by_section.get(
            section_id,
            f"{SECTION_TITLES[section_id]} will summarize the paper's role in the argument.",
        )
    return (
        {
            "abstract": "The abstract summarizes the paper's main claim, the evaluation setting, and the evidence boundary.",
            "introduction": "The introduction frames the research question and motivates why the comparison matters.",
            "related_work": "Related Work positions the study against prior approaches and defines the gap.",
            "methodology": "Methodology describes the intervention and the mechanism being tested.",
            "experiments": "Experiments report the primary comparison, the ablations, and the observed pattern.",
            "conclusion": "The conclusion restates the supported takeaway and the remaining limitation.",
            "appendix": "The appendix supplies reproducibility context and supporting diagnostics.",
        }.get(
            section_id,
            f"{SECTION_TITLES[section_id]} summarizes the paper's contribution to the argument.",
        )
    )


def _build_section_packets_payloads(
    claim_index: dict[str, Any],
    evidence_index: dict[str, Any],
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
    formalization_rows_by_section: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, dict[str, Any]]:
    claims = [
        item for item in _as_list(claim_index.get("claims", [])) if isinstance(item, dict)
    ]
    evidence_rows = [
        item
        for item in _as_list(evidence_index.get("evidence_rows", []))
        if isinstance(item, dict)
    ]
    figure_rows = [
        item
        for item in _as_list(figure_inventory.get("figure_cards", []))
        if isinstance(item, dict)
    ]
    table_rows = [
        item
        for item in _as_list(table_inventory.get("table_cards", []))
        if isinstance(item, dict)
    ]
    packets: dict[str, dict[str, Any]] = {}
    for section_id in ALL_SECTION_IDS:
        section_claim_rows = [
            item
            for item in claims
            if _as_text(item.get("recommended_section", "")) == section_id
        ]
        section_evidence_rows = [
            item
            for item in evidence_rows
            if section_id in _normalize_string_list(item.get("suggested_sections", []))
        ]
        section_figure_rows = [
            item
            for item in figure_rows
            if section_id in _normalize_string_list(item.get("allowed_locations", []))
        ]
        section_table_rows = [
            item
            for item in table_rows
            if section_id in _normalize_string_list(item.get("allowed_locations", []))
        ]
        packet = {
            "schema_version": PAPER_STAGE_V2_SECTION_SOURCE_PACKET_SCHEMA_VERSION,
            "section_id": section_id,
            "section_title": SECTION_TITLES[section_id],
            "section_source_summary": _build_section_source_summary(
                section_id=section_id,
                claim_rows=section_claim_rows,
                evidence_rows=section_evidence_rows,
                figure_rows=section_figure_rows,
                table_rows=section_table_rows,
            ),
            "claim_rows": section_claim_rows,
            "evidence_rows": section_evidence_rows,
            "figure_rows": section_figure_rows,
            "table_rows": section_table_rows,
        }
        if section_id in FORMALIZATION_ROW_SECTION_IDS:
            packet["formalization_rows"] = [
                dict(item)
                for item in _as_list(
                    _as_dict(formalization_rows_by_section).get(section_id, [])
                )
                if isinstance(item, dict)
            ]
        packets[section_id] = packet
    return packets


def _section_packet_paths(paths: dict[str, Path]) -> dict[str, Path]:
    return {
        "abstract": Path(paths["writeup_inputs_abstract_packet_path"]),
        "introduction": Path(paths["writeup_inputs_introduction_packet_path"]),
        "related_work": Path(paths["writeup_inputs_related_work_packet_path"]),
        "methodology": Path(paths["writeup_inputs_methodology_packet_path"]),
        "experiments": Path(paths["writeup_inputs_experiments_packet_path"]),
        "conclusion": Path(paths["writeup_inputs_conclusion_packet_path"]),
        "appendix": Path(paths["writeup_inputs_appendix_packet_path"]),
    }


def _section_source_summaries(section_packets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for section_id in ALL_SECTION_IDS:
        payload = _as_dict(section_packets.get(section_id, {}))
        summaries.append(
            {
                "section_id": section_id,
                "summary": _as_text(payload.get("section_source_summary", "")),
                "claim_count": len(_as_list(payload.get("claim_rows", []))),
                "evidence_count": len(_as_list(payload.get("evidence_rows", []))),
                "figure_count": len(
                    [
                        item
                        for item in _as_list(payload.get("figure_rows", []))
                        if isinstance(item, dict) and _artifact_kind(item) == "figure"
                    ]
                ),
                "table_count": len(_as_list(payload.get("table_rows", []))),
            }
        )
    return summaries


def _materialized_payload_sha256(
    *,
    paper_context_compact: dict[str, Any],
    claim_index: dict[str, Any],
    evidence_index: dict[str, Any],
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
    reference_layout_profile: dict[str, Any],
    section_packets: dict[str, dict[str, Any]],
    planner_input_bundle: dict[str, Any],
    citation_planning_bundle: dict[str, Any],
) -> dict[str, Any]:
    materialized_input_sha256 = _materialized_input_sha256(
        paper_context_compact=paper_context_compact,
        claim_index=claim_index,
        evidence_index=evidence_index,
        figure_inventory=figure_inventory,
        table_inventory=table_inventory,
        reference_layout_profile=reference_layout_profile,
        section_packets=section_packets,
    )
    return {
        **materialized_input_sha256,
        "materialized_input_sha256": materialized_input_sha256,
        "planner_input_bundle_json": _sha256_payload(planner_input_bundle),
        "citation_planning_bundle_json": _sha256_payload(citation_planning_bundle),
    }


def _materialized_input_sha256(
    *,
    paper_context_compact: dict[str, Any],
    claim_index: dict[str, Any],
    evidence_index: dict[str, Any],
    figure_inventory: dict[str, Any],
    table_inventory: dict[str, Any],
    reference_layout_profile: dict[str, Any],
    section_packets: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    return {
        "paper_context_compact_json": _sha256_payload(paper_context_compact),
        "claim_index_json": _sha256_payload(claim_index),
        "evidence_index_json": _sha256_payload(evidence_index),
        "figure_inventory_json": _sha256_payload(figure_inventory),
        "table_inventory_json": _sha256_payload(table_inventory),
        "reference_layout_profile_json": _sha256_payload(reference_layout_profile),
        "section_packet_sha256": {
            section_id: _sha256_payload(_as_dict(section_packets.get(section_id, {})))
            for section_id in ALL_SECTION_IDS
        },
    }


def _build_freeze_metadata_payload(
    *,
    hash_refresh_bundle: dict[str, Any],
    hash_refresh_bundle_path: Path,
) -> dict[str, Any]:
    artifact_set_manifest = _as_dict(hash_refresh_bundle.get("artifact_set_manifest", {}))
    drift_prevention_anchor = _as_dict(
        hash_refresh_bundle.get("drift_prevention_anchor", {})
    )
    approved_artifacts = [
        dict(item)
        for item in _as_list(artifact_set_manifest.get("approved_artifacts", []))
        if isinstance(item, dict)
    ]
    approved_asset_hash_rows = [
        dict(item)
        for item in _as_list(hash_refresh_bundle.get("approved_asset_hash_rows", []))
        if isinstance(item, dict)
    ]
    return {
        "source": "writeup_input_materialization",
        "canonical_owner_subflow_id": WRITEUP_FREEZE_CANONICAL_OWNER_SUBFLOW_ID,
        "canonical_owner_output_key": WRITEUP_FREEZE_CANONICAL_OWNER_OUTPUT_KEY,
        "canonical_freeze_builder_entrypoint": "build_writeup_input_freeze_payloads",
        "compatibility_owner_subflow_id": WRITEUP_FREEZE_COMPAT_SUBFLOW_ID,
        "compatibility_helper_entrypoint": "run_route_plot_hash_refresh",
        "compatibility_hash_refresh_bundle_json": str(hash_refresh_bundle_path),
        "compatibility_status": "temporary_hash_refresh_bundle_compatibility_output",
        "removal_condition": (
            "Remove this compatibility pointer after no downstream caller requires "
            "hash_refresh_bundle.json."
        ),
        "frozen_source_canonical_paths": _as_dict(
            hash_refresh_bundle.get("frozen_source_canonical_paths", {})
        ),
        "frozen_source_sha256": _as_dict(
            hash_refresh_bundle.get("frozen_source_sha256", {})
        ),
        "compatibility_source_paths": _as_dict(
            hash_refresh_bundle.get("compatibility_source_paths", {})
        ),
        "compatibility_source_sha256": _as_dict(
            hash_refresh_bundle.get("compatibility_source_sha256", {})
        ),
        "compatibility_source_status": _as_dict(
            hash_refresh_bundle.get("compatibility_source_status", {})
        ),
        "approved_artifact_count": int(
            artifact_set_manifest.get("approved_artifact_count", 0) or 0
        ),
        "approved_artifacts": approved_artifacts,
        "asset_hashes": approved_asset_hash_rows,
        "artifact_set_manifest": artifact_set_manifest,
        "drift_prevention_anchor": drift_prevention_anchor,
        "artifact_set_sha256": _as_text(
            drift_prevention_anchor.get("artifact_set_sha256", "")
        ),
        "frozen_source_sha256_digest": _as_text(
            drift_prevention_anchor.get("frozen_source_sha256_digest", "")
        ),
        "approved_asset_sha256_digest": _as_text(
            drift_prevention_anchor.get("approved_asset_sha256_digest", "")
        ),
        "freeze_sha256": _as_text(drift_prevention_anchor.get("freeze_sha256", "")),
        "hash_refresh_bundle_sha256": _sha256_payload(hash_refresh_bundle),
    }


def build_writeup_input_freeze_payloads(
    *,
    paths: dict[str, Path],
    artifact_plan_payload: dict[str, Any],
    paper_figure_data_payload: dict[str, Any],
    artifact_visual_qa_payload: dict[str, Any],
    figure_cards_manifest_payload: dict[str, Any],
) -> dict[str, Any]:
    if (
        _as_text(figure_cards_manifest_payload.get("schema_version", ""))
        != FIGURE_CARDS_MANIFEST_SCHEMA_VERSION
    ):
        raise RuntimeError(
            "writeup_input_freeze_figure_cards_manifest_invalid:schema_version"
        )
    validate_artifact_plan_payload(
        artifact_plan_payload,
        error_prefix="writeup_input_freeze_artifact_plan_invalid",
    )
    _validate_writeup_freeze_paper_figure_data_artifact_plan_lineage(
        artifact_plan_payload=artifact_plan_payload,
        paper_figure_data_payload=paper_figure_data_payload,
        error_prefix="writeup_input_freeze_paper_figure_data_artifact_plan",
    )
    validate_artifact_visual_qa_against_paper_figure_data(
        paper_figure_data_payload=paper_figure_data_payload,
        artifact_visual_qa_payload=artifact_visual_qa_payload,
        error_prefix="writeup_input_freeze_artifact_visual_qa_invalid",
    )
    validate_artifact_visual_qa_assets(
        project_dir=Path(paths["project_dir"]),
        artifact_visual_qa_payload=artifact_visual_qa_payload,
        error_prefix="writeup_input_freeze_artifact_visual_asset_invalid",
    )
    artifact_set_manifest = _build_writeup_freeze_artifact_set_manifest(
        artifact_visual_qa_payload
    )
    approved_asset_hash_rows = _writeup_freeze_approved_asset_hash_rows(
        project_dir=Path(paths["project_dir"]),
        artifact_set_manifest=artifact_set_manifest,
    )
    frozen_source_paths = _writeup_freeze_source_canonical_paths(paths)
    frozen_source_sha256 = _writeup_freeze_source_sha256(paths)
    compatibility_source_paths = _writeup_freeze_compatibility_source_paths(paths)
    compatibility_source_sha256 = _writeup_freeze_compatibility_source_sha256(paths)
    compatibility_source_status = _writeup_freeze_compatibility_source_status(paths)
    drift_prevention_anchor = _build_writeup_freeze_drift_prevention_anchor(
        artifact_set_manifest=artifact_set_manifest,
        frozen_source_sha256=frozen_source_sha256,
        approved_asset_hash_rows=approved_asset_hash_rows,
    )
    manifest_payload = _build_writeup_freeze_manifest_payload(
        paths=paths,
        approved_artifact_count=int(
            artifact_set_manifest.get("approved_artifact_count", 0) or 0
        ),
        freeze_sha256=_as_text(drift_prevention_anchor.get("freeze_sha256", "")),
    )
    bundle_payload = {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": WRITEUP_FREEZE_COMPAT_SUBFLOW_ID,
        "display_name": WRITEUP_FREEZE_COMPAT_DISPLAY_NAME,
        "generated_at": utc_now_iso(),
        "bundle_path": str(paths["hash_refresh_bundle_path"]),
        "status_file": str(paths["subflows_path"]),
        "implemented": True,
        "input_dependencies": list(WRITEUP_FREEZE_INPUT_DEPENDENCIES),
        "expected_outputs": list(WRITEUP_FREEZE_EXPECTED_OUTPUTS),
        "materialized_outputs": {
            "hash_refresh_bundle_json": str(paths["hash_refresh_bundle_path"]),
            "paper_stage_v2_manifest_json": str(paths["manifest_path"]),
        },
        "canonical_owner_subflow_id": "writeup_input_materialization",
        "canonical_owner_output_key": "freeze_metadata",
        "compatibility_owner_subflow_id": WRITEUP_FREEZE_COMPAT_SUBFLOW_ID,
        "compatibility_helper_entrypoint": "run_route_plot_hash_refresh",
        "canonical_freeze_builder_entrypoint": "build_writeup_input_freeze_payloads",
        "frozen_source_canonical_paths": frozen_source_paths,
        "frozen_source_sha256": frozen_source_sha256,
        "compatibility_source_paths": compatibility_source_paths,
        "compatibility_source_sha256": compatibility_source_sha256,
        "compatibility_source_status": compatibility_source_status,
        "compatibility_status": "temporary_hash_refresh_bundle_compatibility_output",
        "removal_condition": (
            "Remove hash_refresh_bundle.json and the route_plot_hash_refresh helper "
            "after downstream callers consume writeup_input_materialization "
            "freeze_metadata directly."
        ),
        "artifact_set_manifest": artifact_set_manifest,
        "approved_asset_hash_rows": approved_asset_hash_rows,
        "drift_prevention_anchor": drift_prevention_anchor,
        "completion_contract_satisfied": True,
    }
    notes = [
        "Compatibility helper output: writeup_input_materialization owns the canonical freeze metadata.",
        "artifact_visual_qa remains the source of truth for the approved figure/table artifact set.",
    ]
    owner_note = (
        "Freeze payload construction is owned by writeup_input_materialization; "
        "hash_refresh_bundle.json is a compatibility output."
    )
    notes.append(owner_note)
    bundle_payload["notes"] = notes
    _validate_writeup_freeze_bundle_payload(
        bundle_payload,
        error_prefix="writeup_input_freeze_bundle_invalid",
    )
    freeze_metadata = _build_freeze_metadata_payload(
        hash_refresh_bundle=bundle_payload,
        hash_refresh_bundle_path=Path(paths["hash_refresh_bundle_path"]),
    )
    output_files = [
        str(paths["hash_refresh_bundle_path"]),
        str(paths["manifest_path"]),
    ]
    return {
        "bundle_payload": bundle_payload,
        "manifest_payload": manifest_payload,
        "freeze_metadata": freeze_metadata,
        "output_files": output_files,
        "completion_contract_satisfied": True,
        "missing_core_outputs": [],
        "approved_artifact_count": int(
            artifact_set_manifest.get("approved_artifact_count", 0) or 0
        ),
        "freeze_sha256": _as_text(drift_prevention_anchor.get("freeze_sha256", "")),
    }


def materialize_writeup_input_freeze_bundle(
    *,
    paths: dict[str, Path],
    artifact_plan_payload: dict[str, Any],
    paper_figure_data_payload: dict[str, Any],
    artifact_visual_qa_payload: dict[str, Any],
    figure_cards_manifest_payload: dict[str, Any],
) -> dict[str, Any]:
    payloads = build_writeup_input_freeze_payloads(
        paths=paths,
        artifact_plan_payload=artifact_plan_payload,
        paper_figure_data_payload=paper_figure_data_payload,
        artifact_visual_qa_payload=artifact_visual_qa_payload,
        figure_cards_manifest_payload=figure_cards_manifest_payload,
    )
    bundle_payload = _as_dict(payloads.get("bundle_payload", {}))
    manifest_payload = _as_dict(payloads.get("manifest_payload", {}))
    bundle_payload["writeup_input_materialization_entrypoint"] = (
        "materialize_writeup_input_freeze_bundle"
    )
    freeze_metadata = _build_freeze_metadata_payload(
        hash_refresh_bundle=bundle_payload,
        hash_refresh_bundle_path=Path(paths["hash_refresh_bundle_path"]),
    )
    atomic_write_json(
        paths["hash_refresh_bundle_path"],
        bundle_payload,
        ensure_ascii=False,
        indent=2,
    )
    atomic_write_json(
        paths["manifest_path"],
        manifest_payload,
        ensure_ascii=False,
        indent=2,
    )
    output_files = [
        str(paths["hash_refresh_bundle_path"]),
        str(paths["manifest_path"]),
    ]
    missing_outputs = [path for path in output_files if not Path(path).exists()]
    return {
        "bundle_payload": bundle_payload,
        "manifest_payload": manifest_payload,
        "freeze_metadata": freeze_metadata,
        "output_files": output_files,
        "completion_contract_satisfied": len(missing_outputs) == 0,
        "missing_core_outputs": missing_outputs,
        "approved_artifact_count": int(
            payloads.get("approved_artifact_count", 0) or 0
        ),
        "freeze_sha256": _as_text(payloads.get("freeze_sha256", "")),
    }


def _build_writeup_inputs_manifest_payload(
    *,
    paths: dict[str, Path],
    section_summaries: list[dict[str, Any]],
    governance_summary: dict[str, Any],
    page_constraints: dict[str, Any],
    freeze_metadata: dict[str, Any],
    artifact_review_advice_summary: dict[str, Any],
    artifact_review_advice_source: dict[str, Any],
    artifact_set_freeze_anchor_sha256: str,
    direct_source_canonical_paths: dict[str, str],
    direct_source_sha256: dict[str, str],
    compatibility_source_paths: dict[str, str],
    compatibility_source_sha256: dict[str, str],
    compatibility_source_status: dict[str, str],
    materialized_payload_sha256: dict[str, Any],
) -> dict[str, Any]:
    writeup_inputs_dir = Path(paths["writeup_inputs_dir"])
    packet_paths = _section_packet_paths(paths)
    main_section_packet_paths = {
        section_id: _relative_to(writeup_inputs_dir, packet_paths[section_id])
        for section_id in MAIN_SECTION_IDS
    }
    return {
        "schema_version": PAPER_STAGE_V2_WRITEUP_INPUTS_MANIFEST_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "implemented": True,
        "paper_path": _relative_to(writeup_inputs_dir, Path(paths["paper_path"])),
        "io_contract_path": _relative_to(writeup_inputs_dir, Path(paths["io_contract_path"])),
        "paper_context_compact_json": _relative_to(
            writeup_inputs_dir,
            Path(paths["writeup_inputs_paper_context_path"]),
        ),
        "claim_index_json": _relative_to(
            writeup_inputs_dir,
            Path(paths["writeup_inputs_claim_index_path"]),
        ),
        "evidence_index_json": _relative_to(
            writeup_inputs_dir,
            Path(paths["writeup_inputs_evidence_index_path"]),
        ),
        "figure_inventory_json": _relative_to(
            writeup_inputs_dir,
            Path(paths["writeup_inputs_figure_inventory_path"]),
        ),
        "table_inventory_json": _relative_to(
            writeup_inputs_dir,
            Path(paths["writeup_inputs_table_inventory_path"]),
        ),
        "reference_layout_profile_json": _relative_to(
            writeup_inputs_dir,
            Path(paths["writeup_inputs_reference_layout_profile_path"]),
        ),
        "direct_source_paths": {
            source_key: _relative_to(writeup_inputs_dir, Path(source_path))
            for source_key, source_path in direct_source_canonical_paths.items()
        },
        "direct_source_sha256": dict(direct_source_sha256),
        "compatibility_source_paths": {
            source_key: _relative_to(writeup_inputs_dir, Path(source_path))
            for source_key, source_path in compatibility_source_paths.items()
        },
        "compatibility_source_sha256": dict(compatibility_source_sha256),
        "compatibility_source_status": dict(compatibility_source_status),
        "compatibility_source_policy": _writeup_input_compatibility_source_policy(
            compatibility_source_status
        ),
        "governance_input_paths": {
            "submission_readiness_contract_json": _relative_to(
                writeup_inputs_dir,
                Path(paths["submission_readiness_contract_path"]),
            ),
            "reference_exemplar_profile_json": _relative_to(
                writeup_inputs_dir,
                Path(paths["reference_exemplar_profile_path"]),
            ),
            "paper_stage_policy_json": _relative_to(
                writeup_inputs_dir,
                Path(paths["paper_stage_policy_path"]),
            ),
            "venue_profile_json": _relative_to(
                writeup_inputs_dir,
                Path(paths["venue_profile_path"]),
            ),
        },
        "main_section_packet_paths": main_section_packet_paths,
        "appendix_packet_json": _relative_to(
            writeup_inputs_dir,
            packet_paths["appendix"],
        ),
        "planner_input_bundle_json": _relative_to(
            writeup_inputs_dir,
            Path(paths["planner_input_bundle_path"]),
        ),
        "citation_planning_bundle_json": _relative_to(
            writeup_inputs_dir,
            Path(paths["citation_planning_bundle_path"]),
        ),
        "main_section_order": list(MAIN_SECTION_IDS),
        "section_source_summaries": section_summaries,
        "page_constraints": page_constraints,
        "page_constraints_source": [
            "submission_readiness_contract.json",
            "venue_profile.json",
        ],
        "artifact_set_freeze_anchor_sha256": _as_text(
            artifact_set_freeze_anchor_sha256
        ),
        "freeze_metadata": dict(freeze_metadata),
        "artifact_review_advice_summary": dict(artifact_review_advice_summary),
        "artifact_review_advice_source": dict(artifact_review_advice_source),
        "materialized_payload_sha256": materialized_payload_sha256,
        "governance_summary": governance_summary,
    }


def _build_planner_input_bundle_payload(
    *,
    paths: dict[str, Path],
    section_summaries: list[dict[str, Any]],
    governance_summary: dict[str, Any],
    page_constraints: dict[str, Any],
    direct_source_canonical_paths: dict[str, str],
    direct_source_sha256: dict[str, str],
    compatibility_source_paths: dict[str, str],
    compatibility_source_sha256: dict[str, str],
    compatibility_source_status: dict[str, str],
    materialized_input_sha256: dict[str, Any],
    artifact_set_freeze_anchor_sha256: str,
    freeze_metadata: dict[str, Any],
    artifact_review_advice_summary: dict[str, Any],
    artifact_review_advice_source: dict[str, Any],
) -> dict[str, Any]:
    packet_paths = _section_packet_paths(paths)
    section_packet_paths = {
        section_id: str(packet_paths[section_id])
        for section_id in MAIN_SECTION_IDS
    }
    return {
        "schema_version": PAPER_STAGE_V2_PLANNER_INPUT_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "bundle_path": str(paths["planner_input_bundle_path"]),
        "role": "planner",
        "bundle_scope": "projected_only",
        "paper_context_compact_path": str(paths["writeup_inputs_paper_context_path"]),
        "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
        "evidence_index_path": str(paths["writeup_inputs_evidence_index_path"]),
        "figure_inventory_path": str(paths["writeup_inputs_figure_inventory_path"]),
        "table_inventory_path": str(paths["writeup_inputs_table_inventory_path"]),
        "reference_layout_profile_path": str(
            paths["writeup_inputs_reference_layout_profile_path"]
        ),
        "submission_readiness_contract_path": str(
            paths["submission_readiness_contract_path"]
        ),
        "reference_exemplar_profile_path": str(
            paths["reference_exemplar_profile_path"]
        ),
        "paper_stage_policy_path": str(paths["paper_stage_policy_path"]),
        "venue_profile_path": str(paths["venue_profile_path"]),
        "governance_input_paths": {
            "submission_readiness_contract_path": str(
                paths["submission_readiness_contract_path"]
            ),
            "reference_exemplar_profile_path": str(
                paths["reference_exemplar_profile_path"]
            ),
            "paper_stage_policy_path": str(paths["paper_stage_policy_path"]),
            "venue_profile_path": str(paths["venue_profile_path"]),
        },
        "governance_summary": governance_summary,
        "page_constraints": page_constraints,
        "section_source_summaries": section_summaries[: len(MAIN_SECTION_IDS)],
        "section_source_packet_paths": section_packet_paths,
        "appendix_packet_path": str(packet_paths["appendix"]),
        "main_section_order": list(MAIN_SECTION_IDS),
        "appendix_section_id": "appendix",
        "source_of_truth_mode": "frozen_step5_writeup_inputs",
        "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
        "writeup_inputs_bundle_path": str(paths["writeup_inputs_bundle_path"]),
        "direct_source_canonical_paths": dict(direct_source_canonical_paths),
        "direct_source_sha256": dict(direct_source_sha256),
        "compatibility_source_paths": dict(compatibility_source_paths),
        "compatibility_source_sha256": dict(compatibility_source_sha256),
        "compatibility_source_status": dict(compatibility_source_status),
        "compatibility_source_policy": _writeup_input_compatibility_source_policy(
            compatibility_source_status
        ),
        "materialized_input_sha256": dict(materialized_input_sha256),
        "artifact_set_freeze_anchor_sha256": artifact_set_freeze_anchor_sha256,
        "freeze_metadata": dict(freeze_metadata),
        "artifact_review_advice_summary": dict(artifact_review_advice_summary),
        "artifact_review_advice_source": dict(artifact_review_advice_source),
        "paper_plan_output_path": str(paths["paper_plan_path"]),
        "visible_input_paths": [
            _portable_path_text(paths["writeup_inputs_paper_context_path"]),
            _portable_path_text(paths["writeup_inputs_claim_index_path"]),
            _portable_path_text(paths["writeup_inputs_evidence_index_path"]),
            _portable_path_text(paths["writeup_inputs_figure_inventory_path"]),
            _portable_path_text(paths["writeup_inputs_table_inventory_path"]),
            _portable_path_text(paths["submission_readiness_contract_path"]),
            _portable_path_text(packet_paths["introduction"]),
            _portable_path_text(packet_paths["methodology"]),
            _portable_path_text(packet_paths["experiments"]),
            _portable_path_text(packet_paths["conclusion"]),
        ],
        "visible_output_paths": [str(paths["paper_plan_path"])],
        "project_dir": str(paths["project_dir"]),
    }


def _build_citation_planning_bundle_payload(
    *,
    paths: dict[str, Path],
    governance_summary: dict[str, Any],
    page_constraints: dict[str, Any],
    direct_source_canonical_paths: dict[str, str],
    direct_source_sha256: dict[str, str],
    compatibility_source_paths: dict[str, str],
    compatibility_source_sha256: dict[str, str],
    compatibility_source_status: dict[str, str],
    materialized_input_sha256: dict[str, Any],
    artifact_set_freeze_anchor_sha256: str,
    freeze_metadata: dict[str, Any],
    artifact_review_advice_summary: dict[str, Any],
    artifact_review_advice_source: dict[str, Any],
) -> dict[str, Any]:
    packet_paths = _section_packet_paths(paths)
    section_packet_paths = {
        section_id: str(packet_paths[section_id])
        for section_id in MAIN_SECTION_IDS
    }
    return {
        "schema_version": PAPER_STAGE_V2_CITATION_PLANNING_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "bundle_path": str(paths["citation_planning_bundle_path"]),
        "role": "citation_planner",
        "mode": "candidate_grounding",
        "page_constraints": page_constraints,
        "governance_summary": governance_summary,
        "submission_readiness_contract_path": str(
            paths["submission_readiness_contract_path"]
        ),
        "reference_exemplar_profile_path": str(
            paths["reference_exemplar_profile_path"]
        ),
        "paper_stage_policy_path": str(paths["paper_stage_policy_path"]),
        "venue_profile_path": str(paths["venue_profile_path"]),
        "governance_input_paths": {
            "submission_readiness_contract_path": str(
                paths["submission_readiness_contract_path"]
            ),
            "reference_exemplar_profile_path": str(
                paths["reference_exemplar_profile_path"]
            ),
            "paper_stage_policy_path": str(paths["paper_stage_policy_path"]),
            "venue_profile_path": str(paths["venue_profile_path"]),
        },
        "planner_input_bundle_path": str(paths["planner_input_bundle_path"]),
        "paper_plan_path": str(paths["paper_plan_path"]),
        "paper_context_compact_path": str(paths["writeup_inputs_paper_context_path"]),
        "claim_index_path": str(paths["writeup_inputs_claim_index_path"]),
        "evidence_index_path": str(paths["writeup_inputs_evidence_index_path"]),
        "figure_inventory_path": str(paths["writeup_inputs_figure_inventory_path"]),
        "table_inventory_path": str(paths["writeup_inputs_table_inventory_path"]),
        "reference_layout_profile_path": str(
            paths["writeup_inputs_reference_layout_profile_path"]
        ),
        "section_source_packet_paths": section_packet_paths,
        "appendix_packet_path": str(packet_paths["appendix"]),
        "main_section_order": list(MAIN_SECTION_IDS),
        "appendix_section_id": "appendix",
        "source_of_truth_mode": "frozen_step5_writeup_inputs",
        "writeup_inputs_manifest_path": str(paths["writeup_inputs_manifest_path"]),
        "writeup_inputs_bundle_path": str(paths["writeup_inputs_bundle_path"]),
        "direct_source_canonical_paths": dict(direct_source_canonical_paths),
        "direct_source_sha256": dict(direct_source_sha256),
        "compatibility_source_paths": dict(compatibility_source_paths),
        "compatibility_source_sha256": dict(compatibility_source_sha256),
        "compatibility_source_status": dict(compatibility_source_status),
        "compatibility_source_policy": _writeup_input_compatibility_source_policy(
            compatibility_source_status
        ),
        "materialized_input_sha256": dict(materialized_input_sha256),
        "artifact_set_freeze_anchor_sha256": artifact_set_freeze_anchor_sha256,
        "freeze_metadata": dict(freeze_metadata),
        "artifact_review_advice_summary": dict(artifact_review_advice_summary),
        "artifact_review_advice_source": dict(artifact_review_advice_source),
        "citation_candidate_set_output_path": str(paths["citation_candidate_set_path"]),
        "writer_bundle_output_path": str(paths["writer_draft_bundle_path"]),
        "visible_input_paths": [
            _portable_path_text(paths["submission_readiness_contract_path"]),
            _portable_path_text(paths["reference_exemplar_profile_path"]),
            _portable_path_text(paths["paper_stage_policy_path"]),
            _portable_path_text(paths["venue_profile_path"]),
            _portable_path_text(paths["paper_plan_path"]),
            _portable_path_text(paths["writeup_inputs_paper_context_path"]),
            _portable_path_text(paths["writeup_inputs_claim_index_path"]),
            _portable_path_text(paths["writeup_inputs_evidence_index_path"]),
            _portable_path_text(paths["writeup_inputs_figure_inventory_path"]),
            _portable_path_text(paths["writeup_inputs_table_inventory_path"]),
            _portable_path_text(paths["writeup_inputs_reference_layout_profile_path"]),
            *(_portable_path_text(path) for path in section_packet_paths.values()),
            _portable_path_text(packet_paths["appendix"]),
        ],
        "visible_output_paths": [
            str(paths["citation_candidate_set_path"]),
            str(paths["writer_draft_bundle_path"]),
        ],
        "project_dir": str(paths["project_dir"]),
    }


def _build_writeup_inputs_bundle_payload(
    *,
    paths: dict[str, Path],
    section_summaries: list[dict[str, Any]],
    governance_summary: dict[str, Any],
    freeze_metadata: dict[str, Any],
    direct_source_canonical_paths: dict[str, str],
    direct_source_sha256: dict[str, str],
    compatibility_source_paths: dict[str, str],
    compatibility_source_sha256: dict[str, str],
    compatibility_source_status: dict[str, str],
    materialized_payload_sha256: dict[str, Any],
    artifact_review_advice_summary: dict[str, Any],
    artifact_review_advice_source: dict[str, Any],
) -> dict[str, Any]:
    packet_paths = _section_packet_paths(paths)
    return {
        "schema_version": PAPER_STAGE_V2_BUNDLE_SCHEMA_VERSION,
        "paper_stage_impl": PAPER_STAGE_V2_IMPL,
        "subflow_id": "writeup_input_materialization",
        "display_name": "writeup input materialization",
        "legacy_subflow_id": "writeup_inputs_and_bundle_materialization",
        "legacy_subflow_ids": [
            "route_plot_hash_refresh",
            "writeup_inputs_and_bundle_materialization",
        ],
        "compatibility_status": "temporary_legacy_a_block_alias",
        "removal_condition": (
            "Remove the legacy subflow alias fields after downstream callers consume "
            "writeup_input_materialization and freeze_metadata directly."
        ),
        "bundle_path": str(paths["writeup_inputs_bundle_path"]),
        "status_file": str(paths["subflows_path"]),
        "implemented": True,
        "input_dependencies": list(WRITEUP_INPUT_DEPENDENCIES),
        "compatibility_input_dependencies": list(
            WRITEUP_INPUT_COMPATIBILITY_DEPENDENCIES
        ),
        "expected_outputs": list(WRITEUP_INPUT_EXPECTED_OUTPUTS),
        "compatibility_outputs": {
            "hash_refresh_bundle_json": str(paths["hash_refresh_bundle_path"]),
        },
        "compatibility_output_policy": {
            "status": "temporary_transition_aid",
            "expected_outputs": list(WRITEUP_INPUT_COMPATIBILITY_OUTPUTS),
            "canonical_owner_subflow_id": "writeup_input_materialization",
            "canonical_owner_output_key": "freeze_metadata",
            "removal_condition": (
                "Remove after downstream callers consume writeup_input_materialization "
                "freeze_metadata and no caller requires hash_refresh_bundle.json."
            ),
        },
        "direct_source_canonical_paths": dict(direct_source_canonical_paths),
        "direct_source_sha256": dict(direct_source_sha256),
        "compatibility_source_paths": dict(compatibility_source_paths),
        "compatibility_source_sha256": dict(compatibility_source_sha256),
        "compatibility_source_status": dict(compatibility_source_status),
        "compatibility_source_policy": _writeup_input_compatibility_source_policy(
            compatibility_source_status
        ),
        "materialized_outputs": {
            "writeup_inputs_manifest_json": str(paths["writeup_inputs_manifest_path"]),
            "paper_context_compact_json": str(paths["writeup_inputs_paper_context_path"]),
            "claim_index_json": str(paths["writeup_inputs_claim_index_path"]),
            "evidence_index_json": str(paths["writeup_inputs_evidence_index_path"]),
            "figure_inventory_json": str(paths["writeup_inputs_figure_inventory_path"]),
            "table_inventory_json": str(paths["writeup_inputs_table_inventory_path"]),
            "reference_layout_profile_json": str(
                paths["writeup_inputs_reference_layout_profile_path"]
            ),
            "section_packets_dir": str(paths["writeup_inputs_section_packets_dir"]),
            "planner_input_bundle_json": str(paths["planner_input_bundle_path"]),
            "citation_planning_bundle_json": str(
                paths["citation_planning_bundle_path"]
            ),
        },
        "section_source_summaries": section_summaries,
        "governance_summary": governance_summary,
        "artifact_set_manifest": _as_dict(
            freeze_metadata.get("artifact_set_manifest", {})
        ),
        "drift_prevention_anchor": _as_dict(
            freeze_metadata.get("drift_prevention_anchor", {})
        ),
        "freeze_metadata": dict(freeze_metadata),
        "artifact_review_advice_summary": dict(artifact_review_advice_summary),
        "artifact_review_advice_source": dict(artifact_review_advice_source),
        "materialized_payload_sha256": materialized_payload_sha256,
        "section_packet_paths": {
            section_id: str(packet_paths[section_id]) for section_id in ALL_SECTION_IDS
        },
        "notes": [
            "V2-native writeup inputs are materialized directly from canonical package and visual-QA-cleared plotting artifacts.",
            "Writeup input materialization owns freeze metadata and keeps hash_refresh_bundle.json as a temporary compatibility mirror.",
        ],
    }


def build_writeup_inputs_materialization_payloads(
    *,
    paths: dict[str, Path],
) -> dict[str, Any]:
    (
        submission_readiness_contract,
        reference_exemplar_profile,
        paper_stage_policy,
        venue_profile,
    ) = _load_required_governance_inputs(paths)
    load_and_validate_governance_bundle(
        paths=paths,
        bundle_path=Path(paths["governance_bundle_path"]),
        missing_error_prefix="missing_or_invalid_required_writeup_input",
        invalid_error_prefix="governance_bundle_contract_invalid",
    )
    (
        paper_package_manifest,
        registry,
        claim_graph,
        artifact_plan,
        paper_figure_data,
        artifact_visual_qa,
        figure_cards_manifest,
    ) = _load_required_inputs(paths)
    load_and_validate_evidence_packaging_bundle(
        paths=paths,
        bundle_path=Path(paths["evidence_packaging_bundle_path"]),
        missing_error_prefix="missing_or_invalid_required_writeup_input",
        invalid_error_prefix="evidence_packaging_bundle_contract_invalid",
    )
    implementation_formula_inventory = _load_implementation_formula_inventory(paths)
    artifact_preparation_bundle = load_and_validate_artifact_preparation_bundle(
        paths=paths,
        bundle_path=Path(paths["artifact_preparation_bundle_path"]),
        missing_error_prefix="missing_or_invalid_required_writeup_input",
        invalid_error_prefix="artifact_preparation_bundle_contract_invalid",
    )
    (
        artifact_review_advice_summary,
        artifact_review_advice_source,
    ) = _artifact_review_advice_materialization_payloads(
        artifact_preparation_bundle=artifact_preparation_bundle,
        artifact_preparation_bundle_path=Path(paths["artifact_preparation_bundle_path"]),
    )

    validate_artifact_visual_qa_against_paper_figure_data(
        paper_figure_data_payload=paper_figure_data,
        artifact_visual_qa_payload=artifact_visual_qa,
        error_prefix="artifact_visual_qa_contract_invalid",
    )
    validate_artifact_visual_qa_assets(
        project_dir=Path(paths["project_dir"]),
        artifact_visual_qa_payload=artifact_visual_qa,
        error_prefix="artifact_visual_qa_asset_contract_invalid",
    )
    freeze_payloads = materialize_writeup_input_freeze_bundle(
        paths=paths,
        artifact_plan_payload=artifact_plan,
        paper_figure_data_payload=paper_figure_data,
        artifact_visual_qa_payload=artifact_visual_qa,
        figure_cards_manifest_payload=figure_cards_manifest,
    )
    freeze_metadata = _as_dict(freeze_payloads.get("freeze_metadata", {}))
    if not freeze_metadata:
        raise RuntimeError("writeup_input_materialization_freeze_metadata_missing")
    hash_refresh_bundle = _as_dict(freeze_payloads.get("bundle_payload", {}))
    if not hash_refresh_bundle:
        raise RuntimeError("writeup_input_materialization_freeze_bundle_missing")
    _validate_writeup_freeze_bundle_against_current_inputs(
        paths=paths,
        artifact_plan_payload=artifact_plan,
        paper_figure_data_payload=paper_figure_data,
        artifact_visual_qa_payload=artifact_visual_qa,
        bundle_payload=hash_refresh_bundle,
        error_prefix="hash_refresh_bundle",
    )
    expected_freeze_metadata = _build_freeze_metadata_payload(
        hash_refresh_bundle=hash_refresh_bundle,
        hash_refresh_bundle_path=Path(paths["hash_refresh_bundle_path"]),
    )
    if freeze_metadata != expected_freeze_metadata:
        raise RuntimeError("writeup_input_materialization_freeze_metadata_mismatch")
    materialized_hash_refresh_bundle = _read_json(Path(paths["hash_refresh_bundle_path"]))
    if _sha256_payload(materialized_hash_refresh_bundle) != _sha256_payload(
        hash_refresh_bundle
    ):
        raise RuntimeError(
            "writeup_input_materialization_hash_refresh_compatibility_file_mismatch"
        )
    if _as_list(artifact_visual_qa.get("missing_review_ids", [])):
        raise RuntimeError(
            "artifact_visual_qa_incomplete:"
            + ",".join(_normalize_string_list(artifact_visual_qa.get("missing_review_ids", [])))
        )
    if _as_list(artifact_visual_qa.get("qa_gate_blocking_ids", [])):
        raise RuntimeError(
            "artifact_visual_qa_blocked:"
            + ",".join(_normalize_string_list(artifact_visual_qa.get("qa_gate_blocking_ids", [])))
        )
    direct_source_canonical_paths = _writeup_input_source_canonical_paths(paths)
    direct_source_sha256 = _writeup_input_source_sha256(paths)
    compatibility_source_paths = _writeup_input_compatibility_source_paths(paths)
    compatibility_source_sha256 = _writeup_input_compatibility_source_sha256(paths)
    compatibility_source_status = _writeup_input_compatibility_source_status(paths)

    figure_inventory = _build_figure_inventory_payload(
        figure_cards_manifest,
        artifact_visual_qa,
    )
    table_inventory = _build_table_inventory_payload(
        figure_cards_manifest,
        artifact_visual_qa,
    )
    claim_index = _build_claim_index_payload(
        claim_graph,
        artifact_plan,
        figure_inventory,
        table_inventory,
    )
    evidence_index = _build_evidence_index_payload(
        registry,
        claim_index,
        artifact_plan,
        figure_inventory,
        table_inventory,
    )
    page_constraints = _page_constraints_payload(
        submission_readiness_contract=submission_readiness_contract,
        venue_profile=venue_profile,
    )
    governance_summary = _governance_summary_payload(
        submission_readiness_contract=submission_readiness_contract,
        reference_exemplar_profile=reference_exemplar_profile,
        paper_stage_policy=paper_stage_policy,
        venue_profile=venue_profile,
    )
    paper_context_compact = _build_paper_context_compact_payload(
        paper_package_manifest,
        registry,
        artifact_plan,
        paper_figure_data,
        figure_inventory,
        table_inventory,
        governance_summary,
        page_constraints,
    )
    reference_layout_profile = _build_reference_layout_profile_payload(
        repo_root=Path(paths["repo_root"]),
        reference_exemplar_profile=reference_exemplar_profile,
    )
    section_packets = _build_section_packets_payloads(
        claim_index,
        evidence_index,
        figure_inventory,
        table_inventory,
        _formalization_rows_by_section(implementation_formula_inventory),
    )
    section_summaries = _section_source_summaries(section_packets)
    materialized_input_sha256 = _materialized_input_sha256(
        paper_context_compact=paper_context_compact,
        claim_index=claim_index,
        evidence_index=evidence_index,
        figure_inventory=figure_inventory,
        table_inventory=table_inventory,
        reference_layout_profile=reference_layout_profile,
        section_packets=section_packets,
    )
    artifact_set_freeze_anchor_sha256 = _as_text(
        freeze_metadata.get("freeze_sha256", "")
    )
    planner_input_bundle = _build_planner_input_bundle_payload(
        paths=paths,
        section_summaries=section_summaries,
        governance_summary=governance_summary,
        page_constraints=page_constraints,
        direct_source_canonical_paths=direct_source_canonical_paths,
        direct_source_sha256=direct_source_sha256,
        compatibility_source_paths=compatibility_source_paths,
        compatibility_source_sha256=compatibility_source_sha256,
        compatibility_source_status=compatibility_source_status,
        materialized_input_sha256=materialized_input_sha256,
        artifact_set_freeze_anchor_sha256=artifact_set_freeze_anchor_sha256,
        freeze_metadata=freeze_metadata,
        artifact_review_advice_summary=artifact_review_advice_summary,
        artifact_review_advice_source=artifact_review_advice_source,
    )
    citation_planning_bundle = _build_citation_planning_bundle_payload(
        paths=paths,
        governance_summary=governance_summary,
        page_constraints=page_constraints,
        direct_source_canonical_paths=direct_source_canonical_paths,
        direct_source_sha256=direct_source_sha256,
        compatibility_source_paths=compatibility_source_paths,
        compatibility_source_sha256=compatibility_source_sha256,
        compatibility_source_status=compatibility_source_status,
        materialized_input_sha256=materialized_input_sha256,
        artifact_set_freeze_anchor_sha256=artifact_set_freeze_anchor_sha256,
        freeze_metadata=freeze_metadata,
        artifact_review_advice_summary=artifact_review_advice_summary,
        artifact_review_advice_source=artifact_review_advice_source,
    )
    writeup_manifest = _build_writeup_inputs_manifest_payload(
        paths=paths,
        section_summaries=section_summaries,
        governance_summary=governance_summary,
        page_constraints=page_constraints,
        freeze_metadata=freeze_metadata,
        artifact_review_advice_summary=artifact_review_advice_summary,
        artifact_review_advice_source=artifact_review_advice_source,
        artifact_set_freeze_anchor_sha256=artifact_set_freeze_anchor_sha256,
        direct_source_canonical_paths=direct_source_canonical_paths,
        direct_source_sha256=direct_source_sha256,
        compatibility_source_paths=compatibility_source_paths,
        compatibility_source_sha256=compatibility_source_sha256,
        compatibility_source_status=compatibility_source_status,
        materialized_payload_sha256={},
    )
    materialized_payload_sha256 = _materialized_payload_sha256(
        paper_context_compact=paper_context_compact,
        claim_index=claim_index,
        evidence_index=evidence_index,
        figure_inventory=figure_inventory,
        table_inventory=table_inventory,
        reference_layout_profile=reference_layout_profile,
        section_packets=section_packets,
        planner_input_bundle=planner_input_bundle,
        citation_planning_bundle=citation_planning_bundle,
    )
    writeup_manifest["materialized_payload_sha256"] = materialized_payload_sha256
    writeup_inputs_bundle = _build_writeup_inputs_bundle_payload(
        paths=paths,
        section_summaries=section_summaries,
        governance_summary=governance_summary,
        freeze_metadata=freeze_metadata,
        direct_source_canonical_paths=direct_source_canonical_paths,
        direct_source_sha256=direct_source_sha256,
        compatibility_source_paths=compatibility_source_paths,
        compatibility_source_sha256=compatibility_source_sha256,
        compatibility_source_status=compatibility_source_status,
        materialized_payload_sha256=materialized_payload_sha256,
        artifact_review_advice_summary=artifact_review_advice_summary,
        artifact_review_advice_source=artifact_review_advice_source,
    )
    packet_paths = _section_packet_paths(paths)
    output_files = [
        str(paths["writeup_inputs_manifest_path"]),
        str(paths["writeup_inputs_paper_context_path"]),
        str(paths["writeup_inputs_claim_index_path"]),
        str(paths["writeup_inputs_evidence_index_path"]),
        str(paths["writeup_inputs_figure_inventory_path"]),
        str(paths["writeup_inputs_table_inventory_path"]),
        str(paths["writeup_inputs_reference_layout_profile_path"]),
        *(str(packet_paths[section_id]) for section_id in ALL_SECTION_IDS),
        str(paths["writeup_inputs_bundle_path"]),
        str(paths["planner_input_bundle_path"]),
        str(paths["citation_planning_bundle_path"]),
        str(paths["manifest_path"]),
    ]
    return {
        "writeup_manifest": writeup_manifest,
        "paper_context_compact": paper_context_compact,
        "claim_index": claim_index,
        "evidence_index": evidence_index,
        "figure_inventory": figure_inventory,
        "table_inventory": table_inventory,
        "reference_layout_profile": reference_layout_profile,
        "section_packets": section_packets,
        "section_summaries": section_summaries,
        "planner_input_bundle": planner_input_bundle,
        "citation_planning_bundle": citation_planning_bundle,
        "writeup_inputs_bundle": writeup_inputs_bundle,
        "output_files": output_files,
    }
