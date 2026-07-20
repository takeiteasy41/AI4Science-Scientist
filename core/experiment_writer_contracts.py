from __future__ import annotations

from copy import deepcopy
from typing import Any

from core.artifact_validator import build_stage_artifact_validation_contract
from core.experiment_artifact_contracts import (
    build_canonical_artifact_paths,
    build_experiment_results_dir,
    build_stage_artifact_dir,
    build_stage_evidence_rows_path,
    build_stage_generated_dir,
    build_stage_validation_report_path,
    build_stage_validator_script_path,
    get_required_artifact_keys,
)
from core.experiment_stage_contracts import resolve_stage_name


EXPERIMENT_WRITER_CONTRACT_VERSION = "experiment_writer_contract_v1"


def build_stage_writer_contract(
    stage: Any,
    *,
    artifact_scope_id: str = "",
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    canonical_artifact_paths = build_canonical_artifact_paths(
        include_optional=False,
        artifact_scope_id=artifact_scope_id,
    )
    validator_contract = build_stage_artifact_validation_contract(normalized_stage)
    dataset_manifest_contract = deepcopy(
        validator_contract.get("dataset_manifest_contract", {})
    )
    run_manifest_contract = deepcopy(
        validator_contract.get("run_manifest_contract", {})
    )
    evidence_rows_contract = deepcopy(
        validator_contract.get("evidence_rows_contract", {})
    )
    validation_capture = _augment_writer_validation_capture(
        run_manifest_contract.get("validation_capture", {}),
        stage=normalized_stage,
        artifact_scope_id=artifact_scope_id,
    )
    if isinstance(run_manifest_contract, dict):
        run_manifest_contract["validation_capture"] = validation_capture
    return {
        "contract_version": EXPERIMENT_WRITER_CONTRACT_VERSION,
        "stage": normalized_stage,
        "artifact_scope_id": str(artifact_scope_id or "").strip(),
        "artifact_schema": {
            "required_artifact_keys": list(get_required_artifact_keys()),
            "canonical_artifact_path_keys": list(canonical_artifact_paths.keys()),
            "canonical_artifact_paths": canonical_artifact_paths,
            "experiment_results_dir": build_experiment_results_dir(
                artifact_scope_id=artifact_scope_id
            ),
            "stage_artifact_dir": build_stage_artifact_dir(
                normalized_stage,
                artifact_scope_id=artifact_scope_id,
            ),
            "stage_generated_dir": build_stage_generated_dir(
                normalized_stage,
                artifact_scope_id=artifact_scope_id,
            ),
            "validator_script_path": str(
                validation_capture.get("validator_script_path", "") or ""
            ),
            "validation_report_path": str(
                validation_capture.get("validation_report_path", "") or ""
            ),
            "evidence_rows_path": build_stage_evidence_rows_path(
                normalized_stage,
                artifact_scope_id=artifact_scope_id,
            ),
        },
        "dataset_manifest_contract": dataset_manifest_contract
        if isinstance(dataset_manifest_contract, dict)
        else {},
        "run_manifest_contract": run_manifest_contract
        if isinstance(run_manifest_contract, dict)
        else {},
        "evidence_rows_contract": evidence_rows_contract
        if isinstance(evidence_rows_contract, dict)
        else {},
        "notes": list(validator_contract.get("notes", []))
        if isinstance(validator_contract.get("notes", []), list)
        else [],
    }


def render_stage_writer_contract(
    stage: Any,
    *,
    mode: str = "kickoff",
    artifact_scope_id: str = "",
    focus_fields: list[str] | tuple[str, ...] | None = None,
    compact: bool = True,
) -> str:
    return render_stage_writer_contract_from_payload(
        build_stage_writer_contract(stage, artifact_scope_id=artifact_scope_id),
        mode=mode,
        focus_fields=focus_fields,
        compact=compact,
    )


def render_stage_writer_contract_from_payload(
    contract: Any,
    *,
    mode: str = "kickoff",
    focus_fields: list[str] | tuple[str, ...] | None = None,
    compact: bool = True,
) -> str:
    payload = deepcopy(contract if isinstance(contract, dict) else {})
    stage = str(payload.get("stage", "") or "").strip()
    artifact_schema = (
        payload.get("artifact_schema", {})
        if isinstance(payload.get("artifact_schema", {}), dict)
        else {}
    )
    dataset_contract = (
        payload.get("dataset_manifest_contract", {})
        if isinstance(payload.get("dataset_manifest_contract", {}), dict)
        else {}
    )
    run_manifest_contract = (
        payload.get("run_manifest_contract", {})
        if isinstance(payload.get("run_manifest_contract", {}), dict)
        else {}
    )
    evidence_field_contracts = (
        run_manifest_contract.get("evidence_field_contracts", {})
        if isinstance(run_manifest_contract.get("evidence_field_contracts", {}), dict)
        else {}
    )
    validation_capture = (
        run_manifest_contract.get("validation_capture", {})
        if isinstance(run_manifest_contract.get("validation_capture", {}), dict)
        else {}
    )
    evidence_rows_contract = (
        payload.get("evidence_rows_contract", {})
        if isinstance(payload.get("evidence_rows_contract", {}), dict)
        else {}
    )
    normalized_mode = str(mode or "kickoff").strip().lower()
    focus_set = {
        str(item).strip()
        for item in (focus_fields or [])
        if str(item).strip()
    }
    heading = {
        "kickoff": f"Writer contract ({stage}):",
        "transition": f"Next-stage writer contract ({stage}):",
        "repair": f"Repair writer contract ({stage}):",
        "validator": f"Validator-facing writer contract ({stage}):",
    }.get(normalized_mode, f"Writer contract ({stage}):")
    focused_render = bool(focus_set) and normalized_mode in {"repair", "validator"}

    lines = [heading]
    required_artifact_keys = [
        str(item).strip()
        for item in artifact_schema.get("required_artifact_keys", [])
        if str(item).strip()
    ]
    if required_artifact_keys and not focused_render:
        lines.append("- canonical_artifacts: " + ", ".join(required_artifact_keys))
    canonical_root = str(artifact_schema.get("experiment_results_dir", "") or "").strip()
    stage_artifact_dir = str(
        artifact_schema.get("stage_artifact_dir", "") or ""
    ).strip()
    stage_generated_dir = str(
        artifact_schema.get("stage_generated_dir", "") or ""
    ).strip()
    if canonical_root and (not focused_render or normalized_mode == "repair"):
        lines.append(f"- canonical_root: {canonical_root}")
    if stage_artifact_dir:
        lines.append(f"- stage_artifact_dir: {stage_artifact_dir}")
    if stage_generated_dir and normalized_mode != "transition" and not focused_render:
        lines.append(f"- stage_generated_dir: {stage_generated_dir}")
    evidence_rows_path = str(
        artifact_schema.get("evidence_rows_path", "")
        or evidence_rows_contract.get("path", "")
        or ""
    ).strip()
    evidence_rows_required_row_types = [
        str(item).strip()
        for item in evidence_rows_contract.get("stage_row_types", [])
        if str(item).strip()
    ]
    if evidence_rows_path and evidence_rows_required_row_types:
        lines.append(f"- evidence_rows_path: {evidence_rows_path}")
        lines.append(
            "- evidence_rows required_row_types: "
            + ", ".join(evidence_rows_required_row_types)
        )

    data_source_required_fields = [
        str(item).strip()
        for item in dataset_contract.get("data_source_required_fields", [])
        if str(item).strip()
    ]
    provenance_fields = [
        str(item).strip()
        for item in dataset_contract.get("data_source_provenance_fields", [])
        if str(item).strip()
    ]
    dataset_required_fields = [
        str(item).strip()
        for item in dataset_contract.get("required_fields", [])
        if str(item).strip()
    ]
    if dataset_required_fields and not focused_render:
        dataset_line = (
            "- dataset_manifest required_fields: " + ", ".join(dataset_required_fields)
        )
        if dataset_contract.get("requires_real_data") is True:
            dataset_line += "; requires_real_data=true"
            if provenance_fields:
                dataset_line += "; data_source_provenance=" + ", ".join(
                    provenance_fields
                )
        lines.append(dataset_line)
    if data_source_required_fields and not focused_render:
        lines.append(
            "- data_source required_fields: "
            + ", ".join(data_source_required_fields)
        )
    if provenance_fields and not compact and not focused_render:
        lines.append(
            "- data_source provenance_fields: " + ", ".join(provenance_fields)
        )

    run_required_fields = [
        str(item).strip()
        for item in run_manifest_contract.get("required_fields", [])
        if str(item).strip()
    ]
    if run_required_fields and not focus_set and not focused_render:
        lines.append("- run_manifest required_fields: " + ", ".join(run_required_fields))

    visible_field_contracts = _select_visible_field_contracts(
        evidence_field_contracts,
        validation_capture,
        focus_set=focus_set,
    )
    if focus_set:
        lines.append("- priority_fields: " + ", ".join(sorted(focus_set)))
    if visible_field_contracts:
        lines.extend(
            _render_field_contract_line(
                field_name,
                field_contract,
                compact=compact,
            )
            for field_name, field_contract in visible_field_contracts
        )

    if _should_render_validation_capture(validation_capture, focus_set=focus_set):
        lines.append(
            _render_validation_capture_line(
                validation_capture,
                compact=compact,
            )
        )

    note_lines = _collect_render_notes(
        payload,
        compact=compact,
        focus_set=focus_set,
        visible_field_names={name for name, _ in visible_field_contracts},
        all_field_names=set(evidence_field_contracts.keys()),
    )
    lines.extend(note_lines)
    return "\n".join(line for line in lines if str(line).strip())


def _augment_writer_validation_capture(
    validation_capture: Any,
    *,
    stage: str,
    artifact_scope_id: str = "",
) -> dict[str, Any]:
    payload = deepcopy(validation_capture if isinstance(validation_capture, dict) else {})
    location = str(payload.get("location", "") or "").strip()
    if not location:
        return {
            "location": "",
            "writer_location": "",
            "validator_read_locations": list(
                payload.get("validator_read_locations", [])
            )
            if isinstance(payload.get("validator_read_locations", []), list)
            else [],
            "required_fields": [],
            "manifest_required_fields": [],
            "validator_script_path": "",
            "validation_report_path": "",
            "enforced_by": str(payload.get("enforced_by", "") or "none"),
            "notes": list(payload.get("notes", []))
            if isinstance(payload.get("notes", []), list)
            else [],
        }

    return {
        **payload,
        "location": location,
        "writer_location": location,
        "validator_read_locations": list(payload.get("validator_read_locations", []))
        if isinstance(payload.get("validator_read_locations", []), list)
        else [],
        "required_fields": list(payload.get("required_fields", []))
        if isinstance(payload.get("required_fields", []), list)
        else [],
        "manifest_required_fields": list(payload.get("manifest_required_fields", []))
        if isinstance(payload.get("manifest_required_fields", []), list)
        else [],
        "validator_script_path": build_stage_validator_script_path(
            stage,
            artifact_scope_id=artifact_scope_id,
        ),
        "validation_report_path": build_stage_validation_report_path(
            stage,
            artifact_scope_id=artifact_scope_id,
        ),
        "notes": list(payload.get("notes", []))
        if isinstance(payload.get("notes", []), list)
        else [],
    }


def _select_visible_field_contracts(
    evidence_field_contracts: dict[str, Any],
    validation_capture: dict[str, Any],
    *,
    focus_set: set[str],
) -> list[tuple[str, dict[str, Any]]]:
    visible: list[tuple[str, dict[str, Any]]] = []
    validation_leaf = _location_leaf(validation_capture.get("writer_location", ""))
    validation_required_fields = {
        str(item).strip()
        for item in validation_capture.get("required_fields", [])
        if str(item).strip()
    }
    for field_name, raw_contract in evidence_field_contracts.items():
        if not isinstance(raw_contract, dict):
            continue
        if not focus_set:
            visible.append((field_name, raw_contract))
            continue
        if field_name in focus_set:
            visible.append((field_name, raw_contract))
            continue
        nested_required_fields = raw_contract.get("nested_required_fields", {})
        nested_field_names = {
            str(item).strip()
            for items in (
                nested_required_fields.values()
                if isinstance(nested_required_fields, dict)
                else []
            )
            for item in (items if isinstance(items, list) else [])
            if str(item).strip()
        }
        required_fields = {
            str(item).strip()
            for item in raw_contract.get("required_fields", [])
            if str(item).strip()
        }
        if focus_set & required_fields:
            visible.append((field_name, raw_contract))
            continue
        if focus_set & nested_field_names:
            visible.append((field_name, raw_contract))
            continue
        if (
            validation_leaf
            and field_name == validation_leaf
            and focus_set & validation_required_fields
        ):
            visible.append((field_name, raw_contract))
    return visible


def _should_render_validation_capture(
    validation_capture: dict[str, Any],
    *,
    focus_set: set[str],
) -> bool:
    location = str(validation_capture.get("writer_location", "") or "").strip()
    if not location:
        return False
    if not focus_set:
        return True
    if _location_leaf(location) in focus_set:
        return True
    required_fields = {
        str(item).strip()
        for item in validation_capture.get("required_fields", [])
        if str(item).strip()
    }
    return bool(focus_set & required_fields)


def _render_field_contract_line(
    field_name: str,
    field_contract: dict[str, Any],
    *,
    compact: bool,
) -> str:
    location = str(
        field_contract.get("location", f"stage_evidence.{field_name}") or ""
    ).strip()
    parts = [f"- {location}"]
    required_fields = [
        str(item).strip()
        for item in field_contract.get("required_fields", [])
        if str(item).strip()
    ]
    if required_fields:
        parts.append("required_fields=" + ", ".join(required_fields))
    allowed_shapes = [
        str(item).strip()
        for item in field_contract.get("allowed_shapes", [])
        if str(item).strip()
    ]
    if allowed_shapes:
        parts.append("allowed_shapes=" + " | ".join(allowed_shapes))
    nested_required_fields = (
        field_contract.get("nested_required_fields", {})
        if isinstance(field_contract.get("nested_required_fields", {}), dict)
        else {}
    )
    if nested_required_fields:
        nested_parts = []
        for parent_key, child_fields in nested_required_fields.items():
            children = [
                str(item).strip()
                for item in (child_fields if isinstance(child_fields, list) else [])
                if str(item).strip()
            ]
            if children:
                nested_parts.append(
                    f"{str(parent_key).strip()} -> {', '.join(children)}"
                )
        if nested_parts:
            parts.append("nested_fields=" + " ; ".join(nested_parts))
    required_values = [
        str(item).strip()
        for item in field_contract.get("required_values", [])
        if str(item).strip()
    ]
    if required_values:
        parts.append("required_values=" + ", ".join(required_values))
    if not compact:
        notes = [
            str(item).strip()
            for item in field_contract.get("notes", [])
            if str(item).strip()
        ]
        read_locations = [
            str(item).strip()
            for item in field_contract.get("validator_read_locations", [])
            if str(item).strip()
        ]
        if read_locations:
            parts.append("validator_reads=" + ", ".join(read_locations))
        if notes:
            parts.append("notes=" + " | ".join(notes))
    return "; ".join(parts)


def _render_validation_capture_line(
    validation_capture: dict[str, Any],
    *,
    compact: bool,
) -> str:
    location = str(validation_capture.get("writer_location", "") or "").strip()
    required_fields = [
        str(item).strip()
        for item in validation_capture.get("required_fields", [])
        if str(item).strip()
    ]
    validator_script_path = str(
        validation_capture.get("validator_script_path", "") or ""
    ).strip()
    validation_report_path = str(
        validation_capture.get("validation_report_path", "") or ""
    ).strip()
    parts = [
        f"- validation_capture: {location}",
        "required_fields=" + ", ".join(required_fields),
    ]
    if validator_script_path:
        parts.append(f"validator_script={validator_script_path}")
    if validation_report_path:
        parts.append(f"validation_report={validation_report_path}")
    if not compact:
        enforced_by = str(validation_capture.get("enforced_by", "") or "").strip()
        read_locations = [
            str(item).strip()
            for item in validation_capture.get("validator_read_locations", [])
            if str(item).strip()
        ]
        notes = [
            str(item).strip()
            for item in validation_capture.get("notes", [])
            if str(item).strip()
        ]
        if enforced_by:
            parts.append(f"enforced_by={enforced_by}")
        if read_locations:
            parts.append("validator_reads=" + ", ".join(read_locations))
        if notes:
            parts.append("notes=" + " | ".join(notes))
    return "; ".join(parts)


def _collect_render_notes(
    payload: dict[str, Any],
    *,
    compact: bool,
    focus_set: set[str],
    visible_field_names: set[str],
    all_field_names: set[str],
) -> list[str]:
    dataset_contract = (
        payload.get("dataset_manifest_contract", {})
        if isinstance(payload.get("dataset_manifest_contract", {}), dict)
        else {}
    )
    run_manifest_contract = (
        payload.get("run_manifest_contract", {})
        if isinstance(payload.get("run_manifest_contract", {}), dict)
        else {}
    )
    note_pool: list[str] = []
    for source in (
        dataset_contract.get("notes", []),
        run_manifest_contract.get("notes", []),
        payload.get("notes", []),
    ):
        if not isinstance(source, list):
            continue
        for item in source:
            note = str(item).strip()
            if note:
                note_pool.append(note)
    deduped_notes: list[str] = []
    seen = set()
    for note in note_pool:
        if note in seen:
            continue
        seen.add(note)
        deduped_notes.append(note)
    if not deduped_notes:
        return []
    if compact and focus_set:
        return []
    if focus_set:
        filtered = []
        for note in deduped_notes:
            lowered = note.lower()
            mentions_focus = any(
                field.lower() in lowered for field in focus_set | visible_field_names
            )
            mentions_other_field = any(
                field.lower() in lowered
                for field in (all_field_names - focus_set - visible_field_names)
            )
            if mentions_focus and not mentions_other_field:
                filtered.append(note)
        deduped_notes = filtered or deduped_notes[:1]
    if compact:
        deduped_notes = deduped_notes[:3]
    return [f"- note: {note}" for note in deduped_notes]


def _location_leaf(location: Any) -> str:
    normalized = str(location or "").strip()
    if not normalized:
        return ""
    return normalized.split(".")[-1].strip()


__all__ = [
    "EXPERIMENT_WRITER_CONTRACT_VERSION",
    "build_stage_writer_contract",
    "render_stage_writer_contract",
    "render_stage_writer_contract_from_payload",
]
