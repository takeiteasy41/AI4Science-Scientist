from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from core.paper_section_normalization import SIX_SECTION_ORDER

from .contracts import (
    PAPER_STAGE_V2_EXACT_PAGE_AGGREGATE_MAX_RATIO,
    PAPER_STAGE_V2_PAPER_PLAN_SCHEMA_VERSION,
)


APPENDIX_SECTION_ID = "appendix"
VALID_SECTION_IDS = set(SIX_SECTION_ORDER) | {APPENDIX_SECTION_ID}
CLAIM_DISPOSITION_VALUES = {"main", "appendix", "defer", "exclude"}
EVIDENCE_USAGE_VALUES = {"main", "appendix", "support_only", "do_not_use"}
SOURCE_OF_TRUTH_MODE = "frozen_step5_writeup_inputs"
TRIMMING_SECTION_ORDER = (
    "related_work",
    "introduction",
    "conclusion",
    "methodology",
    "experiments",
    "abstract",
)
REQUIRED_GOVERNANCE_PATH_KEYS = (
    "submission_readiness_contract_path",
    "reference_exemplar_profile_path",
    "paper_stage_policy_path",
    "venue_profile_path",
)
BLOCKER_CLASSIFICATION_SOURCE_VALUES = {
    "blocked_items",
    "known_risks",
    "claim_downgrade_rules",
}
BLOCKER_CLASSIFICATION_SEVERITY_VALUES = {
    "hard_blocker",
    "claim_scope_risk",
    "downstream_scope_risk",
    "waivable_scope_risk",
    "known_risk",
}
BLOCKER_CLASSIFICATION_CATEGORY_VALUES = {
    "missing_primary_evidence",
    "missing_required_input",
    "claim_wording_boundary",
    "evidence_scope_boundary",
    "citation_source_scope",
    "artifact_scope_boundary",
    "appendix_scope_boundary",
    "page_or_schema_scope",
    "other",
}
NON_BLOCKING_BLOCKER_SEVERITIES = {
    "claim_scope_risk",
    "downstream_scope_risk",
    "waivable_scope_risk",
    "known_risk",
}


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


def _is_int_like(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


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


def _raise(prefix: str, code: str) -> None:
    raise RuntimeError(f"{prefix}:{code}")


def _require_dict(payload: dict[str, Any], field_name: str, prefix: str) -> dict[str, Any]:
    value = payload.get(field_name, None)
    if not isinstance(value, dict):
        _raise(prefix, f"missing_required_field:{field_name}")
    return dict(value)


def _require_list(payload: dict[str, Any], field_name: str, prefix: str) -> list[Any]:
    value = payload.get(field_name, None)
    if not isinstance(value, list):
        _raise(prefix, f"missing_required_field:{field_name}")
    return list(value)


def _require_string(payload: dict[str, Any], field_name: str, prefix: str) -> str:
    text = _as_text(payload.get(field_name, ""))
    if not text:
        _raise(prefix, f"missing_required_field:{field_name}")
    return text


def _validate_string_list(value: Any, *, field_name: str, prefix: str) -> list[str]:
    if not isinstance(value, list):
        _raise(prefix, f"missing_required_field:{field_name}")
    normalized = _normalize_string_list(value)
    if len(normalized) != len(value):
        _raise(prefix, f"invalid_string_list:{field_name}")
    return normalized


def _validate_blocker_classifications(
    payload: dict[str, Any],
    *,
    blocked_items: list[str],
    known_risks: list[str],
    claim_downgrade_rules: list[str],
    prefix: str,
) -> None:
    raw_classifications = _require_list(payload, "blocker_classifications", prefix)
    source_lengths = {
        "blocked_items": len(blocked_items),
        "known_risks": len(known_risks),
        "claim_downgrade_rules": len(claim_downgrade_rules),
    }
    seen_source_indexes: set[tuple[str, int]] = set()
    covered_blocked_item_indexes: set[int] = set()
    expected_keys = {
        "source",
        "source_index",
        "severity",
        "category",
        "blocks_stage",
        "rationale",
    }

    for row in raw_classifications:
        if not isinstance(row, dict):
            _raise(prefix, "blocker_classification_not_object")
        unexpected_keys = set(row) - expected_keys
        if unexpected_keys:
            _raise(
                prefix,
                f"blocker_classification_unexpected_field:{sorted(unexpected_keys)[0]}",
            )
        source = _as_text(row.get("source", ""))
        if source not in BLOCKER_CLASSIFICATION_SOURCE_VALUES:
            _raise(prefix, f"blocker_classification_invalid_source:{source}")
        source_index_value = row.get("source_index", None)
        if not isinstance(source_index_value, int) or isinstance(source_index_value, bool):
            _raise(prefix, "blocker_classification_invalid_source_index")
        source_index = int(source_index_value)
        if source_index < 0 or source_index >= source_lengths[source]:
            _raise(
                prefix,
                f"blocker_classification_source_index_out_of_range:{source}:{source_index}",
            )
        source_key = (source, source_index)
        if source_key in seen_source_indexes:
            _raise(prefix, f"blocker_classification_duplicate_for_source:{source}:{source_index}")
        seen_source_indexes.add(source_key)

        severity = _as_text(row.get("severity", ""))
        if severity not in BLOCKER_CLASSIFICATION_SEVERITY_VALUES:
            _raise(prefix, f"blocker_classification_invalid_severity:{severity}")
        category = _as_text(row.get("category", ""))
        if category not in BLOCKER_CLASSIFICATION_CATEGORY_VALUES:
            _raise(prefix, f"blocker_classification_invalid_category:{category}")
        blocks_stage = row.get("blocks_stage", None)
        if not isinstance(blocks_stage, bool):
            _raise(prefix, "blocker_classification_blocks_stage_not_boolean")
        if not isinstance(row.get("rationale", ""), str):
            _raise(prefix, "blocker_classification_rationale_not_string")
        if source != "blocked_items" and blocks_stage:
            _raise(
                prefix,
                f"blocker_classification_non_blocked_source_blocks_stage:{source}:{source_index}",
            )
        if severity == "hard_blocker" and not blocks_stage:
            _raise(prefix, f"blocker_classification_inconsistent_blocks_stage:{source}:{source_index}")
        if severity in NON_BLOCKING_BLOCKER_SEVERITIES and blocks_stage:
            _raise(prefix, f"blocker_classification_inconsistent_blocks_stage:{source}:{source_index}")
        if source == "blocked_items":
            covered_blocked_item_indexes.add(source_index)

    for blocked_index in range(len(blocked_items)):
        if blocked_index not in covered_blocked_item_indexes:
            _raise(prefix, f"blocker_classification_missing_for_blocked_item:{blocked_index}")


def _payload_ids(
    rows: list[Any],
    *,
    id_field: str,
    field_name: str,
    prefix: str,
) -> list[str]:
    normalized_rows = [row for row in rows if isinstance(row, dict)]
    if len(normalized_rows) != len(rows):
        _raise(prefix, f"invalid_payload_list:{field_name}")
    ids = [_as_text(row.get(id_field, "")) for row in normalized_rows]
    if any(not item for item in ids):
        _raise(prefix, f"invalid_payload_list:{field_name}")
    if len(ids) != len(set(ids)):
        _raise(prefix, f"duplicate_payload_id:{field_name}")
    return ids


def _validate_required_paths(
    payload: dict[str, Any],
    *,
    prefix: str,
) -> None:
    for field_name in (
        "planner_input_bundle_path",
        "planner_input_bundle_sha256",
        "writeup_inputs_manifest_path",
        "writeup_inputs_bundle_path",
        "writeup_inputs_bundle_sha256",
    ):
        if field_name.endswith("_sha256"):
            _require_string(payload, field_name, prefix)
            continue
        path_text = _require_string(payload, field_name, prefix)
        if not Path(path_text).exists():
            _raise(prefix, f"path_does_not_exist:{field_name}")
    governance_input_paths = _require_dict(payload, "governance_input_paths", prefix)
    for field_name in REQUIRED_GOVERNANCE_PATH_KEYS:
        path_text = _as_text(governance_input_paths.get(field_name, ""))
        if not path_text:
            _raise(prefix, f"governance_input_path_missing:{field_name}")
        if not Path(path_text).exists():
            _raise(prefix, f"path_does_not_exist:governance_input_paths.{field_name}")
    for field_name in ("section_execution_plan", "appendix_assignments"):
        rows_or_payload = payload.get(field_name, None)
        if field_name == "section_execution_plan":
            for row in _as_list(rows_or_payload):
                if not isinstance(row, dict):
                    _raise(prefix, f"invalid_payload_list:{field_name}")
                section_packet_path = _as_text(row.get("section_packet_path", ""))
                if not section_packet_path or not Path(section_packet_path).exists():
                    _raise(
                        prefix,
                        f"path_does_not_exist:{field_name}.{_as_text(row.get('section_id', 'unknown'))}.section_packet_path",
                    )
        else:
            appendix_assignments = _as_dict(rows_or_payload)
            section_packet_path = _as_text(
                appendix_assignments.get("section_packet_path", "")
            )
            if not section_packet_path or not Path(section_packet_path).exists():
                _raise(prefix, "path_does_not_exist:appendix_assignments.section_packet_path")


def _bundle_required_json(
    bundle_payload: dict[str, Any],
    *,
    field_name: str,
    prefix: str,
) -> dict[str, Any]:
    path_text = _as_text(bundle_payload.get(field_name, ""))
    if not path_text:
        _raise(prefix, f"bundle_field_missing:{field_name}")
    path = Path(path_text)
    if not path.exists():
        _raise(prefix, f"path_does_not_exist:bundle.{field_name}")
    payload = _read_json(path)
    if not payload:
        _raise(prefix, f"bundle_json_missing_or_invalid:{field_name}")
    return payload


def _current_materialized_input_sha256_from_planner_bundle(
    planner_bundle: dict[str, Any],
    *,
    prefix: str,
) -> dict[str, Any]:
    section_packet_paths = (
        planner_bundle.get("section_source_packet_paths", {})
        if isinstance(planner_bundle.get("section_source_packet_paths", {}), dict)
        else {}
    )
    section_packet_sha256: dict[str, str] = {}
    for section_id in SIX_SECTION_ORDER:
        path_text = _as_text(section_packet_paths.get(section_id, ""))
        if not path_text:
            _raise(prefix, f"bundle_field_missing:section_source_packet_paths.{section_id}")
        path = Path(path_text)
        if not path.exists():
            _raise(
                prefix,
                f"path_does_not_exist:bundle.section_source_packet_paths.{section_id}",
            )
        payload = _read_json(path)
        if not payload:
            _raise(
                prefix,
                f"bundle_json_missing_or_invalid:section_source_packet_paths.{section_id}",
            )
        section_packet_sha256[section_id] = _sha256_payload(payload)
    appendix_packet_path = Path(
        _require_string(planner_bundle, "appendix_packet_path", prefix)
    )
    if not appendix_packet_path.exists():
        _raise(prefix, "path_does_not_exist:bundle.appendix_packet_path")
    appendix_packet_payload = _read_json(appendix_packet_path)
    if not appendix_packet_payload:
        _raise(prefix, "bundle_json_missing_or_invalid:appendix_packet_path")
    section_packet_sha256[APPENDIX_SECTION_ID] = _sha256_payload(appendix_packet_payload)
    return {
        "paper_context_compact_json": _sha256_payload(
            _bundle_required_json(
                planner_bundle,
                field_name="paper_context_compact_path",
                prefix=prefix,
            )
        ),
        "claim_index_json": _sha256_payload(
            _bundle_required_json(
                planner_bundle,
                field_name="claim_index_path",
                prefix=prefix,
            )
        ),
        "evidence_index_json": _sha256_payload(
            _bundle_required_json(
                planner_bundle,
                field_name="evidence_index_path",
                prefix=prefix,
            )
        ),
        "figure_inventory_json": _sha256_payload(
            _bundle_required_json(
                planner_bundle,
                field_name="figure_inventory_path",
                prefix=prefix,
            )
        ),
        "table_inventory_json": _sha256_payload(
            _bundle_required_json(
                planner_bundle,
                field_name="table_inventory_path",
                prefix=prefix,
            )
        ),
        "reference_layout_profile_json": _sha256_payload(
            _bundle_required_json(
                planner_bundle,
                field_name="reference_layout_profile_path",
                prefix=prefix,
            )
        ),
        "section_packet_sha256": section_packet_sha256,
    }


def _validate_lineage_rebind(payload: dict[str, Any], *, prefix: str) -> None:
    planner_bundle_path = Path(_require_string(payload, "planner_input_bundle_path", prefix))
    writeup_inputs_bundle_path = Path(
        _require_string(payload, "writeup_inputs_bundle_path", prefix)
    )
    planner_bundle = _read_json(planner_bundle_path)
    writeup_inputs_bundle = _read_json(writeup_inputs_bundle_path)
    if not planner_bundle:
        _raise(prefix, "planner_input_bundle_missing_or_invalid")
    if not writeup_inputs_bundle:
        _raise(prefix, "writeup_inputs_bundle_missing_or_invalid")
    if _sha256_payload(planner_bundle) != _require_string(
        payload, "planner_input_bundle_sha256", prefix
    ):
        _raise(prefix, "planner_input_bundle_sha256_mismatch")
    if _sha256_payload(writeup_inputs_bundle) != _require_string(
        payload, "writeup_inputs_bundle_sha256", prefix
    ):
        _raise(prefix, "writeup_inputs_bundle_sha256_mismatch")
    if _as_text(planner_bundle.get("bundle_path", "")) != str(planner_bundle_path):
        _raise(prefix, "planner_input_bundle_path_mismatch")
    if _as_text(planner_bundle.get("writeup_inputs_bundle_path", "")) != str(
        writeup_inputs_bundle_path
    ):
        _raise(prefix, "planner_writeup_inputs_bundle_path_mismatch")
    if _as_text(writeup_inputs_bundle.get("bundle_path", "")) != str(
        writeup_inputs_bundle_path
    ):
        _raise(prefix, "writeup_inputs_bundle_path_mismatch")
    expected_direct_source_sha256 = _require_dict(
        payload,
        "direct_source_sha256",
        prefix,
    )
    expected_materialized_input_sha256 = _require_dict(
        payload,
        "materialized_input_sha256",
        prefix,
    )
    current_direct_source_sha256 = _as_dict(planner_bundle.get("direct_source_sha256", {}))
    current_materialized_input_sha256 = _as_dict(
        planner_bundle.get("materialized_input_sha256", {})
    )
    if current_direct_source_sha256 != expected_direct_source_sha256:
        _raise(prefix, "direct_source_sha256_mismatch")
    if current_materialized_input_sha256 != expected_materialized_input_sha256:
        _raise(prefix, "materialized_input_sha256_mismatch")
    if _as_dict(writeup_inputs_bundle.get("direct_source_sha256", {})) != expected_direct_source_sha256:
        _raise(prefix, "writeup_inputs_direct_source_sha256_mismatch")
    current_writeup_materialized_input_sha256 = _as_dict(
        _as_dict(writeup_inputs_bundle.get("materialized_payload_sha256", {})).get(
            "materialized_input_sha256",
            {},
        )
    )
    if current_writeup_materialized_input_sha256 != expected_materialized_input_sha256:
        _raise(prefix, "writeup_inputs_materialized_input_sha256_mismatch")
    current_materialized_input_sha256 = _current_materialized_input_sha256_from_planner_bundle(
        planner_bundle,
        prefix=prefix,
    )
    if current_materialized_input_sha256 != expected_materialized_input_sha256:
        _raise(prefix, "current_materialized_input_sha256_mismatch")
    if _as_text(planner_bundle.get("artifact_set_freeze_anchor_sha256", "")) != _as_text(
        payload.get("artifact_set_freeze_anchor_sha256", "")
    ):
        _raise(prefix, "artifact_set_freeze_anchor_sha256_mismatch")


def validate_paper_plan_payload(
    paper_plan_payload: dict[str, Any],
    *,
    error_prefix: str = "paper_plan_contract_invalid",
    require_existing_paths: bool = False,
    expected_planner_input_bundle_path: str | None = None,
    expected_writeup_inputs_bundle_path: str | None = None,
) -> None:
    payload = dict(paper_plan_payload) if isinstance(paper_plan_payload, dict) else None
    if not isinstance(payload, dict):
        _raise(error_prefix, "payload_not_object")
    if _as_text(payload.get("schema_version", "")) != PAPER_STAGE_V2_PAPER_PLAN_SCHEMA_VERSION:
        _raise(error_prefix, "schema_version")

    for field_name in (
        "governance_input_paths",
        "governance_summary",
        "planner_input_bundle_path",
        "planner_input_bundle_sha256",
        "writeup_inputs_manifest_path",
        "writeup_inputs_bundle_path",
        "writeup_inputs_bundle_sha256",
        "source_of_truth_mode",
        "artifact_set_freeze_anchor_sha256",
        "direct_source_sha256",
        "materialized_input_sha256",
        "storyline",
        "section_order",
        "section_objectives",
        "section_budget_guidance",
        "section_execution_plan",
        "claim_decisions",
        "evidence_decisions",
        "figure_requirements",
        "appendix_stub_plan",
        "appendix_assignments",
        "main_vs_appendix_policy",
        "claim_downgrade_rules",
        "trimming_order",
        "plan_blocked",
        "known_risks",
        "blocked_items",
        "blocker_classifications",
    ):
        if field_name not in payload:
            _raise(error_prefix, f"missing_required_field:{field_name}")

    governance_input_paths = _require_dict(payload, "governance_input_paths", error_prefix)
    for key in REQUIRED_GOVERNANCE_PATH_KEYS:
        if not _as_text(governance_input_paths.get(key, "")):
            _raise(error_prefix, f"governance_input_path_missing:{key}")
    governance_summary = _require_dict(payload, "governance_summary", error_prefix)
    if not governance_summary:
        _raise(error_prefix, "governance_summary_empty")

    if _require_string(payload, "source_of_truth_mode", error_prefix) != SOURCE_OF_TRUTH_MODE:
        _raise(error_prefix, "source_of_truth_mode")
    _require_string(payload, "planner_input_bundle_path", error_prefix)
    _require_string(payload, "planner_input_bundle_sha256", error_prefix)
    _require_string(payload, "writeup_inputs_manifest_path", error_prefix)
    _require_string(payload, "writeup_inputs_bundle_path", error_prefix)
    _require_string(payload, "writeup_inputs_bundle_sha256", error_prefix)
    _require_string(payload, "artifact_set_freeze_anchor_sha256", error_prefix)
    _require_dict(payload, "direct_source_sha256", error_prefix)
    _require_dict(payload, "materialized_input_sha256", error_prefix)
    _require_string(payload, "storyline", error_prefix)
    _require_string(payload, "main_vs_appendix_policy", error_prefix)

    section_order = _validate_string_list(
        payload.get("section_order", []),
        field_name="section_order",
        prefix=error_prefix,
    )
    if section_order != list(SIX_SECTION_ORDER):
        _raise(error_prefix, "section_order")

    section_objectives = _require_list(payload, "section_objectives", error_prefix)
    if len(section_objectives) != len(SIX_SECTION_ORDER):
        _raise(error_prefix, "section_objectives_count")
    section_objectives_by_id: dict[str, str] = {}
    ordered_objective_ids: list[str] = []
    for row in section_objectives:
        if not isinstance(row, dict):
            _raise(error_prefix, "invalid_payload_list:section_objectives")
        section_id = _require_string(row, "section_id", error_prefix)
        objective = _require_string(row, "objective", error_prefix)
        if section_id not in SIX_SECTION_ORDER:
            _raise(error_prefix, f"invalid_section_objective_section:{section_id}")
        ordered_objective_ids.append(section_id)
        if section_id in section_objectives_by_id:
            _raise(error_prefix, f"duplicate_section_objective:{section_id}")
        section_objectives_by_id[section_id] = objective
    if ordered_objective_ids != list(SIX_SECTION_ORDER):
        _raise(error_prefix, "section_objectives_order")

    claim_decisions = _require_list(payload, "claim_decisions", error_prefix)
    claim_decisions_by_section: dict[str, list[str]] = {section_id: [] for section_id in VALID_SECTION_IDS}
    appendix_claim_ids_from_decisions: list[str] = []
    seen_claim_ids: set[str] = set()
    for row in claim_decisions:
        if not isinstance(row, dict):
            _raise(error_prefix, "invalid_payload_list:claim_decisions")
        claim_id = _require_string(row, "claim_id", error_prefix)
        section_id = _require_string(row, "section_id", error_prefix)
        disposition = _require_string(row, "disposition", error_prefix)
        _require_string(row, "rationale", error_prefix)
        if claim_id in seen_claim_ids:
            _raise(error_prefix, f"duplicate_claim_id:{claim_id}")
        seen_claim_ids.add(claim_id)
        if section_id not in VALID_SECTION_IDS:
            _raise(error_prefix, f"invalid_claim_section:{section_id}")
        if disposition not in CLAIM_DISPOSITION_VALUES:
            _raise(error_prefix, f"invalid_claim_disposition:{claim_id}")
        if disposition == "main" and section_id not in SIX_SECTION_ORDER:
            _raise(error_prefix, f"main_claim_not_in_main_section:{claim_id}")
        if disposition == "appendix" and section_id != APPENDIX_SECTION_ID:
            _raise(error_prefix, f"appendix_claim_not_in_appendix:{claim_id}")
        if disposition in {"main", "appendix"}:
            claim_decisions_by_section.setdefault(section_id, []).append(claim_id)
        if disposition == "appendix":
            appendix_claim_ids_from_decisions.append(claim_id)

    evidence_decisions = _require_list(payload, "evidence_decisions", error_prefix)
    main_or_support_evidence_by_section: dict[str, list[str]] = {
        section_id: [] for section_id in SIX_SECTION_ORDER
    }
    support_only_evidence_by_section: dict[str, list[str]] = {
        section_id: [] for section_id in SIX_SECTION_ORDER
    }
    appendix_evidence_ids_from_decisions: list[str] = []
    summary_evidence_allowed_ids: list[str] = []
    for row in evidence_decisions:
        if not isinstance(row, dict):
            _raise(error_prefix, "invalid_payload_list:evidence_decisions")
        evidence_id = _require_string(row, "evidence_id", error_prefix)
        section_id = _require_string(row, "section_id", error_prefix)
        usage = _require_string(row, "usage", error_prefix)
        _require_string(row, "rationale", error_prefix)
        if section_id not in VALID_SECTION_IDS:
            _raise(error_prefix, f"invalid_evidence_section:{evidence_id}")
        if usage not in EVIDENCE_USAGE_VALUES:
            _raise(error_prefix, f"invalid_evidence_usage:{evidence_id}")
        if usage == "main" and section_id not in SIX_SECTION_ORDER:
            _raise(error_prefix, f"main_evidence_not_in_main_section:{evidence_id}")
        if usage == "appendix" and section_id != APPENDIX_SECTION_ID:
            _raise(error_prefix, f"appendix_evidence_not_in_appendix:{evidence_id}")
        if usage in {"main", "support_only"} and section_id in SIX_SECTION_ORDER:
            main_or_support_evidence_by_section[section_id].append(evidence_id)
            if evidence_id not in summary_evidence_allowed_ids:
                summary_evidence_allowed_ids.append(evidence_id)
        if usage == "support_only" and section_id in SIX_SECTION_ORDER:
            support_only_evidence_by_section[section_id].append(evidence_id)
        if usage == "appendix":
            appendix_evidence_ids_from_decisions.append(evidence_id)

    figure_requirements = _require_list(payload, "figure_requirements", error_prefix)
    figure_requirements_by_section: dict[str, list[str]] = {}
    appendix_figure_requirement_ids: list[str] = []
    for row in figure_requirements:
        if not isinstance(row, dict):
            _raise(error_prefix, "invalid_payload_list:figure_requirements")
        section_id = _require_string(row, "section_id", error_prefix)
        if section_id not in VALID_SECTION_IDS:
            _raise(error_prefix, f"invalid_figure_requirement_section:{section_id}")
        if section_id in figure_requirements_by_section:
            _raise(error_prefix, f"duplicate_figure_requirement_section:{section_id}")
        required_ids = _validate_string_list(
            row.get("required_figure_ids", []),
            field_name=f"figure_requirements.{section_id}.required_figure_ids",
            prefix=error_prefix,
        )
        figure_requirements_by_section[section_id] = required_ids
        if section_id == APPENDIX_SECTION_ID:
            appendix_figure_requirement_ids = required_ids

    appendix_stub_plan = _require_dict(payload, "appendix_stub_plan", error_prefix)
    appendix_stub_claim_ids = _validate_string_list(
        appendix_stub_plan.get("claim_ids", []),
        field_name="appendix_stub_plan.claim_ids",
        prefix=error_prefix,
    )
    appendix_stub_evidence_ids = _validate_string_list(
        appendix_stub_plan.get("evidence_ids", []),
        field_name="appendix_stub_plan.evidence_ids",
        prefix=error_prefix,
    )
    appendix_stub_figure_ids = _validate_string_list(
        appendix_stub_plan.get("figure_ids", []),
        field_name="appendix_stub_plan.figure_ids",
        prefix=error_prefix,
    )
    _require_string(appendix_stub_plan, "objective", error_prefix)
    _require_string(appendix_stub_plan, "handoff_notes", error_prefix)
    if appendix_stub_claim_ids != _normalize_string_list(appendix_claim_ids_from_decisions):
        _raise(error_prefix, "appendix_stub_plan_claim_ids_mismatch")
    if appendix_stub_evidence_ids != _normalize_string_list(appendix_evidence_ids_from_decisions):
        _raise(error_prefix, "appendix_stub_plan_evidence_ids_mismatch")
    if appendix_stub_figure_ids != _normalize_string_list(appendix_figure_requirement_ids):
        _raise(error_prefix, "appendix_stub_plan_figure_ids_mismatch")

    section_budget_guidance = _require_dict(payload, "section_budget_guidance", error_prefix)
    if not _is_int_like(section_budget_guidance.get("main_text_page_target", None)):
        _raise(error_prefix, "section_budget_guidance_main_text_page_target")
    if not _is_int_like(section_budget_guidance.get("page_limit", None)):
        _raise(error_prefix, "section_budget_guidance_page_limit")
    _require_string(section_budget_guidance, "main_text_page_policy", error_prefix)
    budget_sections = _require_list(section_budget_guidance, "sections", error_prefix)
    if len(budget_sections) != len(SIX_SECTION_ORDER):
        _raise(error_prefix, "section_budget_guidance_sections_count")
    ordered_budget_ids: list[str] = []
    for row in budget_sections:
        if not isinstance(row, dict):
            _raise(error_prefix, "invalid_payload_list:section_budget_guidance.sections")
        section_id = _require_string(row, "section_id", error_prefix)
        if section_id not in SIX_SECTION_ORDER:
            _raise(error_prefix, f"invalid_section_budget_section:{section_id}")
        ordered_budget_ids.append(section_id)
        if not _is_number(row.get("target_pages", None)):
            _raise(error_prefix, f"section_budget_guidance_target_pages:{section_id}")
        if not _is_int_like(row.get("target_paragraphs", None)):
            _raise(error_prefix, f"section_budget_guidance_target_paragraphs:{section_id}")
        if not _is_int_like(row.get("target_words", None)):
            _raise(error_prefix, f"section_budget_guidance_target_words:{section_id}")
        if not _is_int_like(row.get("target_visual_slots", None)):
            _raise(error_prefix, f"section_budget_guidance_target_visual_slots:{section_id}")
        _require_string(row, "budget_priority", error_prefix)
    if ordered_budget_ids != list(SIX_SECTION_ORDER):
        _raise(error_prefix, "section_budget_guidance_sections_order")

    main_text_page_policy = _as_text(
        section_budget_guidance.get("main_text_page_policy", "")
    ).lower()
    if main_text_page_policy == "exact":
        target_words = sum(
            int(row.get("target_words", 0) or 0) for row in budget_sections
        )
        aggregate_target_words = section_budget_guidance.get(
            "aggregate_target_words", None
        )
        aggregate_max_words = section_budget_guidance.get("aggregate_max_words", None)
        if not _is_int_like(aggregate_target_words):
            _raise(error_prefix, "section_budget_guidance_aggregate_target_words")
        if not _is_int_like(aggregate_max_words):
            _raise(error_prefix, "section_budget_guidance_aggregate_max_words")
        if int(aggregate_target_words) != target_words:
            _raise(error_prefix, "section_budget_guidance_aggregate_target_mismatch")
        expected_aggregate_max = int(
            round(target_words * PAPER_STAGE_V2_EXACT_PAGE_AGGREGATE_MAX_RATIO)
        )
        if int(aggregate_max_words) != expected_aggregate_max:
            _raise(error_prefix, "section_budget_guidance_aggregate_max_mismatch")

    section_execution_plan = _require_list(payload, "section_execution_plan", error_prefix)
    if len(section_execution_plan) != len(SIX_SECTION_ORDER):
        _raise(error_prefix, "section_execution_plan_count")
    ordered_execution_ids: list[str] = []
    execution_by_section: dict[str, dict[str, Any]] = {}
    for row in section_execution_plan:
        if not isinstance(row, dict):
            _raise(error_prefix, "invalid_payload_list:section_execution_plan")
        section_id = _require_string(row, "section_id", error_prefix)
        if section_id not in SIX_SECTION_ORDER:
            _raise(error_prefix, f"invalid_section_execution_plan_section:{section_id}")
        if section_id in execution_by_section:
            _raise(error_prefix, f"duplicate_section_execution_plan:{section_id}")
        ordered_execution_ids.append(section_id)
        execution_by_section[section_id] = row
        if _require_string(row, "objective", error_prefix) != section_objectives_by_id.get(
            section_id, ""
        ):
            _raise(error_prefix, f"section_execution_plan_objective_mismatch:{section_id}")
        _require_string(row, "section_source_summary", error_prefix)
        _require_string(row, "section_packet_path", error_prefix)
        required_claim_ids = _validate_string_list(
            row.get("required_claim_ids", []),
            field_name=f"section_execution_plan.{section_id}.required_claim_ids",
            prefix=error_prefix,
        )
        expected_claim_ids = _normalize_string_list(
            claim_decisions_by_section.get(section_id, [])
        )
        if required_claim_ids != expected_claim_ids:
            _raise(
                error_prefix,
                f"section_execution_plan_required_claim_ids_mismatch:{section_id}",
            )
        required_evidence_ids = _validate_string_list(
            row.get("required_evidence_ids", []),
            field_name=f"section_execution_plan.{section_id}.required_evidence_ids",
            prefix=error_prefix,
        )
        if required_evidence_ids != _normalize_string_list(
            main_or_support_evidence_by_section.get(section_id, [])
        ):
            _raise(
                error_prefix,
                f"section_execution_plan_required_evidence_ids_mismatch:{section_id}",
            )
        summary_evidence_ids = _validate_string_list(
            row.get("summary_evidence_ids", []),
            field_name=f"section_execution_plan.{section_id}.summary_evidence_ids",
            prefix=error_prefix,
        )
        if section_id in {"related_work", "methodology", "experiments"} and summary_evidence_ids:
            _raise(
                error_prefix,
                f"section_execution_plan_summary_evidence_ids_invalid:{section_id}",
            )
        if any(evidence_id not in summary_evidence_allowed_ids for evidence_id in summary_evidence_ids):
            _raise(
                error_prefix,
                f"section_execution_plan_summary_evidence_ids_unknown:{section_id}",
            )
        required_figure_ids = _validate_string_list(
            row.get("required_figure_ids", []),
            field_name=f"section_execution_plan.{section_id}.required_figure_ids",
            prefix=error_prefix,
        )
        required_table_ids = _validate_string_list(
            row.get("required_table_ids", []),
            field_name=f"section_execution_plan.{section_id}.required_table_ids",
            prefix=error_prefix,
        )
        figure_payload_ids = _payload_ids(
            _require_list(row, "figure_payloads", error_prefix),
            id_field="figure_id",
            field_name=f"section_execution_plan.{section_id}.figure_payloads",
            prefix=error_prefix,
        )
        table_payload_ids = _payload_ids(
            _require_list(row, "table_payloads", error_prefix),
            id_field="figure_id",
            field_name=f"section_execution_plan.{section_id}.table_payloads",
            prefix=error_prefix,
        )
        claim_payload_ids = _payload_ids(
            _require_list(row, "claim_payloads", error_prefix),
            id_field="claim_id",
            field_name=f"section_execution_plan.{section_id}.claim_payloads",
            prefix=error_prefix,
        )
        evidence_payload_ids = _payload_ids(
            _require_list(row, "evidence_payloads", error_prefix),
            id_field="evidence_id",
            field_name=f"section_execution_plan.{section_id}.evidence_payloads",
            prefix=error_prefix,
        )
        summary_evidence_payload_ids = _payload_ids(
            _require_list(row, "summary_evidence_payloads", error_prefix),
            id_field="evidence_id",
            field_name=f"section_execution_plan.{section_id}.summary_evidence_payloads",
            prefix=error_prefix,
        )
        if claim_payload_ids != required_claim_ids:
            _raise(
                error_prefix,
                f"section_execution_plan_claim_payloads_mismatch:{section_id}",
            )
        if evidence_payload_ids != required_evidence_ids:
            _raise(
                error_prefix,
                f"section_execution_plan_evidence_payloads_mismatch:{section_id}",
            )
        if summary_evidence_payload_ids != summary_evidence_ids:
            _raise(
                error_prefix,
                f"section_execution_plan_summary_evidence_payloads_mismatch:{section_id}",
            )
        if figure_payload_ids != required_figure_ids:
            _raise(
                error_prefix,
                f"section_execution_plan_figure_payloads_mismatch:{section_id}",
            )
        if table_payload_ids != required_table_ids:
            _raise(
                error_prefix,
                f"section_execution_plan_table_payloads_mismatch:{section_id}",
            )
        if _normalize_string_list(
            figure_requirements_by_section.get(section_id, [])
        ) != _normalize_string_list(required_figure_ids + required_table_ids):
            _raise(
                error_prefix,
                f"section_execution_plan_required_visual_ids_mismatch:{section_id}",
            )
    if ordered_execution_ids != list(SIX_SECTION_ORDER):
        _raise(error_prefix, "section_execution_plan_order")

    appendix_assignments = _require_dict(payload, "appendix_assignments", error_prefix)
    if _require_string(appendix_assignments, "objective", error_prefix) != _as_text(
        appendix_stub_plan.get("objective", "")
    ):
        _raise(error_prefix, "appendix_assignments_objective_mismatch")
    if _require_string(appendix_assignments, "handoff_notes", error_prefix) != _as_text(
        appendix_stub_plan.get("handoff_notes", "")
    ):
        _raise(error_prefix, "appendix_assignments_handoff_notes_mismatch")
    _require_string(appendix_assignments, "section_source_summary", error_prefix)
    _require_string(appendix_assignments, "section_packet_path", error_prefix)
    appendix_assignment_claim_ids = _validate_string_list(
        appendix_assignments.get("claim_ids", []),
        field_name="appendix_assignments.claim_ids",
        prefix=error_prefix,
    )
    appendix_assignment_evidence_ids = _validate_string_list(
        appendix_assignments.get("evidence_ids", []),
        field_name="appendix_assignments.evidence_ids",
        prefix=error_prefix,
    )
    appendix_assignment_figure_ids = _validate_string_list(
        appendix_assignments.get("figure_ids", []),
        field_name="appendix_assignments.figure_ids",
        prefix=error_prefix,
    )
    appendix_assignment_table_ids = _validate_string_list(
        appendix_assignments.get("table_ids", []),
        field_name="appendix_assignments.table_ids",
        prefix=error_prefix,
    )
    if appendix_assignment_claim_ids != appendix_stub_claim_ids:
        _raise(error_prefix, "appendix_assignments_claim_ids_mismatch")
    if appendix_assignment_evidence_ids != appendix_stub_evidence_ids:
        _raise(error_prefix, "appendix_assignments_evidence_ids_mismatch")
    if _normalize_string_list(
        appendix_assignment_figure_ids + appendix_assignment_table_ids
    ) != _normalize_string_list(appendix_figure_requirement_ids):
        _raise(error_prefix, "appendix_assignments_visual_ids_mismatch")
    appendix_claim_payload_ids = _payload_ids(
        _require_list(appendix_assignments, "claim_payloads", error_prefix),
        id_field="claim_id",
        field_name="appendix_assignments.claim_payloads",
        prefix=error_prefix,
    )
    appendix_evidence_payload_ids = _payload_ids(
        _require_list(appendix_assignments, "evidence_payloads", error_prefix),
        id_field="evidence_id",
        field_name="appendix_assignments.evidence_payloads",
        prefix=error_prefix,
    )
    appendix_figure_payload_ids = _payload_ids(
        _require_list(appendix_assignments, "figure_payloads", error_prefix),
        id_field="figure_id",
        field_name="appendix_assignments.figure_payloads",
        prefix=error_prefix,
    )
    appendix_table_payload_ids = _payload_ids(
        _require_list(appendix_assignments, "table_payloads", error_prefix),
        id_field="figure_id",
        field_name="appendix_assignments.table_payloads",
        prefix=error_prefix,
    )
    if appendix_claim_payload_ids != appendix_assignment_claim_ids:
        _raise(error_prefix, "appendix_assignments_claim_payloads_mismatch")
    if appendix_evidence_payload_ids != appendix_assignment_evidence_ids:
        _raise(error_prefix, "appendix_assignments_evidence_payloads_mismatch")
    if appendix_figure_payload_ids != appendix_assignment_figure_ids:
        _raise(error_prefix, "appendix_assignments_figure_payloads_mismatch")
    if appendix_table_payload_ids != appendix_assignment_table_ids:
        _raise(error_prefix, "appendix_assignments_table_payloads_mismatch")

    trimming_order = _require_list(payload, "trimming_order", error_prefix)
    if len(trimming_order) != len(TRIMMING_SECTION_ORDER):
        _raise(error_prefix, "trimming_order_count")
    ordered_trim_sections: list[str] = []
    observed_ranks: list[int] = []
    for row in trimming_order:
        if not isinstance(row, dict):
            _raise(error_prefix, "invalid_payload_list:trimming_order")
        section_id = _require_string(row, "section_id", error_prefix)
        if section_id not in TRIMMING_SECTION_ORDER:
            _raise(error_prefix, f"invalid_trimming_order_section:{section_id}")
        ordered_trim_sections.append(section_id)
        rank = row.get("rank", None)
        if not _is_int_like(rank):
            _raise(error_prefix, f"invalid_trimming_order_rank:{section_id}")
        observed_ranks.append(int(rank))
        _require_string(row, "trim_strategy", error_prefix)
        candidate_support_only_ids = _validate_string_list(
            row.get("candidate_support_only_evidence_ids", []),
            field_name=f"trimming_order.{section_id}.candidate_support_only_evidence_ids",
            prefix=error_prefix,
        )
        if candidate_support_only_ids != _normalize_string_list(
            support_only_evidence_by_section.get(section_id, [])
        ):
            _raise(
                error_prefix,
                f"trimming_order_candidate_support_only_evidence_ids_mismatch:{section_id}",
            )
        protected_figure_ids = _validate_string_list(
            row.get("protected_figure_ids", []),
            field_name=f"trimming_order.{section_id}.protected_figure_ids",
            prefix=error_prefix,
        )
        protected_table_ids = _validate_string_list(
            row.get("protected_table_ids", []),
            field_name=f"trimming_order.{section_id}.protected_table_ids",
            prefix=error_prefix,
        )
        execution_row = execution_by_section.get(section_id, {})
        if protected_figure_ids != _normalize_string_list(
            _as_dict(execution_row).get("required_figure_ids", [])
        ):
            _raise(
                error_prefix,
                f"trimming_order_protected_figure_ids_mismatch:{section_id}",
            )
        if protected_table_ids != _normalize_string_list(
            _as_dict(execution_row).get("required_table_ids", [])
        ):
            _raise(
                error_prefix,
                f"trimming_order_protected_table_ids_mismatch:{section_id}",
            )
    if ordered_trim_sections != list(TRIMMING_SECTION_ORDER):
        _raise(error_prefix, "trimming_order_sections_order")
    if observed_ranks != list(range(1, len(TRIMMING_SECTION_ORDER) + 1)):
        _raise(error_prefix, "trimming_order_ranks")

    claim_downgrade_rules = _validate_string_list(
        payload.get("claim_downgrade_rules", []),
        field_name="claim_downgrade_rules",
        prefix=error_prefix,
    )
    known_risks = _validate_string_list(
        payload.get("known_risks", []),
        field_name="known_risks",
        prefix=error_prefix,
    )
    blocked_items = _validate_string_list(
        payload.get("blocked_items", []),
        field_name="blocked_items",
        prefix=error_prefix,
    )
    plan_blocked = _require_dict(payload, "plan_blocked", error_prefix)
    if not isinstance(plan_blocked.get("blocked", None), bool):
        _raise(error_prefix, "plan_blocked_blocked_flag")
    blocked_reasons = _validate_string_list(
        plan_blocked.get("reasons", []),
        field_name="plan_blocked.reasons",
        prefix=error_prefix,
    )
    if blocked_reasons != blocked_items:
        _raise(error_prefix, "plan_blocked_reasons_mismatch")
    if bool(plan_blocked.get("blocked", False)) != bool(blocked_items):
        _raise(error_prefix, "plan_blocked_flag_mismatch")
    _validate_blocker_classifications(
        payload,
        blocked_items=blocked_items,
        known_risks=known_risks,
        claim_downgrade_rules=claim_downgrade_rules,
        prefix=error_prefix,
    )

    if require_existing_paths:
        _validate_required_paths(payload, prefix=error_prefix)
        _validate_lineage_rebind(payload, prefix=error_prefix)
    if expected_planner_input_bundle_path is not None and Path(
        _require_string(payload, "planner_input_bundle_path", error_prefix)
    ).resolve() != Path(expected_planner_input_bundle_path).resolve():
        _raise(error_prefix, "planner_input_bundle_path_rebind_mismatch")
    if expected_writeup_inputs_bundle_path is not None and Path(
        _require_string(payload, "writeup_inputs_bundle_path", error_prefix)
    ).resolve() != Path(expected_writeup_inputs_bundle_path).resolve():
        _raise(error_prefix, "writeup_inputs_bundle_path_rebind_mismatch")
