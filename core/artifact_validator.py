from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

try:
    from core.experiment_schema import (
        ArtifactFileStatus,
        ArtifactProbe,
        ArtifactValidationResult,
        model_to_payload,
    )
except ModuleNotFoundError as exc:
    if exc.name != "pydantic":
        raise

    class _FallbackSchemaModel:
        def __init__(self, payload: Any | None = None) -> None:
            self._payload = payload if isinstance(payload, dict) else {}

        @classmethod
        def model_validate(cls, payload: Any) -> "_FallbackSchemaModel":
            return cls(payload if isinstance(payload, dict) else {})

        def model_dump(self, *, mode: str = "python") -> dict[str, Any]:
            _ = mode
            return dict(self._payload)

    class ArtifactFileStatus(_FallbackSchemaModel):
        pass

    class ArtifactProbe(_FallbackSchemaModel):
        pass

    class ArtifactValidationResult(_FallbackSchemaModel):
        pass

    def model_to_payload(model: Any) -> dict[str, Any]:
        if hasattr(model, "model_dump"):
            try:
                payload = model.model_dump(mode="python")
            except TypeError:
                payload = model.model_dump()
            return payload if isinstance(payload, dict) else {}
        if isinstance(model, dict):
            return dict(model)
        return {}
from core.experiment_manifest_contracts import (
    DATASET_MANIFEST_REQUIRED_FIELDS,
    DATA_SOURCE_PROVENANCE_FIELDS,
    DATA_SOURCE_REQUIRED_FIELDS,
    EVIDENCE_ROWS_SCHEMA_VERSION,
    EVIDENCE_ROW_COMMON_REQUIRED_FIELDS,
    EVIDENCE_ROW_PROMOTION_STATUS_VALUES,
    EVIDENCE_ROW_RECOMMENDED_USAGE_VALUES,
    EVIDENCE_ROW_TYPE_REQUIRED_FIELDS,
    HOST_CLAIMABILITY_TIER_VALUES,
    REAL_DATA_REQUIRED_STAGES,
    RUN_MANIFEST_REQUIRED_FIELDS,
    STAGE_EVIDENCE_ROWS_REQUIRED_ROW_TYPES,
    STAGE_RUN_MANIFEST_EVIDENCE_FIELDS,
    STAGE_RUN_MANIFEST_VALIDATION_FIELDS,
    STAGE_VALIDATOR_REPORT_FILENAMES,
)
from core.experiment_artifact_contracts import (
    LEGACY_RESULTS_DIR,
    PROJECT_ROOT_DIR,
    ROOT_RESULTS_DIR,
    build_canonical_artifact_paths,
    build_stage_evidence_rows_path,
    build_experiment_results_dir,
    build_stage_artifact_dir,
    build_stage_generated_dir,
    build_stage_validation_report_path,
    build_stage_validator_script_path,
    try_extract_artifact_scope_id,
)
from core.experiment_stage_contracts import resolve_stage_name


ARTIFACT_VALIDATION_CONTRACT_VERSION = "artifact_validation_contract_v1"

_COMMON_VALIDATION_CAPTURE_FIELDS = (
    "validator_script",
    "validation_report_path",
    "validator_status",
    "validator_exit_code",
)

_VALIDATION_CAPTURE_LOCATIONS = {
    "stage1_basic_validation": "validation",
    "stage2_real_dataset_validation": "stage_evidence.stage2_artifact_validation",
    "stage3_systematic_tuning": "validation",
    "stage4_research_exploration": "validation",
    "stage5_component_ablation": "validation",
    "completed": "",
}

_VALIDATION_CAPTURE_ENFORCEMENT = {
    "stage1_basic_validation": "artifact_validation_summary",
    "stage2_real_dataset_validation": "stage2_stage_evidence_and_artifact_validation_summary",
    "stage3_systematic_tuning": "run_manifest_validation_and_artifact_validation_summary",
    "stage4_research_exploration": "run_manifest_validation_and_artifact_validation_summary",
    "stage5_component_ablation": "run_manifest_validation_and_artifact_validation_summary",
    "completed": "none",
}

_VALIDATION_CAPTURE_READ_LOCATIONS = {
    "stage1_basic_validation": ("validation",),
    "stage2_real_dataset_validation": (
        "stage_evidence.stage2_artifact_validation",
    ),
    "stage3_systematic_tuning": ("validation",),
    "stage4_research_exploration": ("validation",),
    "stage5_component_ablation": ("validation",),
    "completed": (),
}

_DATASET_MANIFEST_STAGE_NOTES = {
    "stage1_basic_validation": (
        "Keep mirrored_to_root=true and write canonical_artifact_paths in dataset_manifest.json as well as run_manifest.json.",
        "Keep dataset_id, url, version, or citation directly on data_source.",
    ),
    "stage2_real_dataset_validation": (
        "Keep source/dataset_name/dataset_id pinned to the helper-selected fixed candidate.",
        "Put narrower PDB-pair or chain-split details under split/description/helper metadata.",
        "Stage 2 data must stay real, traceable, and non-synthetic.",
    ),
    "stage3_systematic_tuning": (
        "Stage 3 tuning must stay on the established real-data path.",
    ),
    "stage4_research_exploration": (
        "Stage 4 exploration must stay grounded in real, traceable data.",
    ),
    "stage5_component_ablation": (
        "Stage 5 ablation must stay grounded in the established real-data evaluation context.",
    ),
    "completed": (
        "Completed packaging should preserve the producing stage provenance instead of relabeling scientific evidence.",
    ),
}

_RUN_MANIFEST_STAGE_NOTES = {
    "stage1_basic_validation": (
        "Metrics must expose at least one numeric value at top level or under a top-level metrics object.",
        "code_entrypoints should point to stage-owned runnable code under the stage generated directory.",
    ),
    "stage2_real_dataset_validation": (
        "Keep Stage 2 writer-facing evidence flat under stage_evidence.stage2_artifact_validation and stage_evidence.hypothesis_faithful_validation.",
    ),
    "stage3_systematic_tuning": (
        "Stage 3 baseline_comparison must keep provenance for both compared numbers.",
    ),
    "stage4_research_exploration": (
        "Stage 4 novelty_note cannot be left as placeholder-only prose.",
    ),
    "stage5_component_ablation": (
        "Stage 5 ablation evidence must keep controlled_fairness_check truthful and non-empty.",
    ),
    "completed": (
        "Completed packaging does not introduce a new validator capture; preserve the producing stage validation evidence.",
    ),
}

_EVIDENCE_ROW_CLAIMABILITY_ORDER = (
    "none",
    "diagnostic_only",
    "appendix_only",
    "supporting_only",
    "main_text_candidate",
)
_EVIDENCE_ROW_PROXY_MARKERS = (
    "proxy backbone",
    "proxy_backbone",
    "proxy-only",
    "proxy only",
    "proxy path",
    "lightweight proxy",
    "toy ",
    "placeholder",
)
_EVIDENCE_ROW_ARTIFACT_ONLY_MARKERS = (
    "artifact-only",
    "artifact only",
    "narrative-only",
    "narrative only",
    "report-only",
    "report only",
)
_EVIDENCE_ROW_PREFLIGHT_MARKERS = (
    "preflight",
    "smoke run",
    "smoke-run",
    "bootstrap",
)


def _resolve_manifest_expected_stage(
    *,
    current_stage: Any | None,
    manifest_stage: str,
) -> str:
    if current_stage is None:
        return manifest_stage
    expected_stage = resolve_stage_name(
        current_stage,
        manifest_stage or "stage1_basic_validation",
    )
    # "completed" is the packaging boundary; manifests should retain the
    # scientific stage that produced the evidence instead of being relabeled.
    if expected_stage == "completed" and manifest_stage:
        return manifest_stage
    return expected_stage


def _resolve_manifest_stage_artifact_dir(
    raw_stage_artifact_dir: Any,
    *,
    stage_name: str,
    expected_stage: str,
    artifact_scope_id: str,
) -> str:
    normalized_stage_artifact_dir = str(raw_stage_artifact_dir or "").strip()
    if normalized_stage_artifact_dir:
        return normalized_stage_artifact_dir
    return build_stage_artifact_dir(
        stage_name or expected_stage or "stage1_basic_validation",
        artifact_scope_id=artifact_scope_id,
    )


def _resolve_manifest_is_real_data(
    payload: Any,
    data_source: Any,
) -> Any:
    if not isinstance(payload, dict):
        return None
    is_real_data = payload.get("is_real_data")
    if isinstance(is_real_data, bool):
        return is_real_data
    if isinstance(data_source, dict):
        nested_is_real_data = data_source.get("is_real_data")
        if isinstance(nested_is_real_data, bool):
            return nested_is_real_data
    return is_real_data


def _metric_value_is_numeric(value: Any) -> bool:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return True
    if isinstance(value, dict):
        for key in ("value", "final", "mean"):
            nested = value.get(key)
            if isinstance(nested, (int, float)) and not isinstance(nested, bool):
                return True
        return any(_metric_value_is_numeric(nested) for nested in value.values())
    if isinstance(value, (list, tuple)):
        return any(_metric_value_is_numeric(item) for item in value)
    return False


def _normalize_code_entrypoint_paths(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized: list[str] = []
    for item in value:
        if isinstance(item, dict):
            candidate = str(
                item.get("path", "") or item.get("entrypoint", "") or item.get("command", "")
            ).strip()
        else:
            candidate = str(item or "").strip()
        if candidate:
            normalized.append(candidate)
    return normalized


def _infer_artifact_scope_id_from_paths(*paths: Any) -> str:
    for raw_path in paths:
        scope_id = try_extract_artifact_scope_id(raw_path)
        if scope_id:
            return scope_id
    return ""


def _infer_artifact_scope_id_from_manifest_payload(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    canonical_artifact_paths = (
        payload.get("canonical_artifact_paths", {})
        if isinstance(payload.get("canonical_artifact_paths", {}), dict)
        else {}
    )
    validation = (
        payload.get("validation", {})
        if isinstance(payload.get("validation", {}), dict)
        else {}
    )
    stage_evidence = (
        payload.get("stage_evidence", {})
        if isinstance(payload.get("stage_evidence", {}), dict)
        else {}
    )
    return _infer_artifact_scope_id_from_paths(
        payload.get("stage_artifact_dir", ""),
        canonical_artifact_paths.get("metrics_json", ""),
        canonical_artifact_paths.get("dataset_manifest_json", ""),
        canonical_artifact_paths.get("run_manifest_json", ""),
        canonical_artifact_paths.get("report_md", ""),
        validation.get("validator_script", ""),
        validation.get("validation_report_path", ""),
        (
            stage_evidence.get("stage2_artifact_validation", {})
            if isinstance(stage_evidence.get("stage2_artifact_validation", {}), dict)
            else {}
        ).get("validator_script", ""),
        (
            stage_evidence.get("stage2_artifact_validation", {})
            if isinstance(stage_evidence.get("stage2_artifact_validation", {}), dict)
            else {}
        ).get("validation_report_path", ""),
    )


def validate_dataset_manifest_payload(
    payload: Any,
    *,
    current_stage: Any | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {
            "present": False,
            "ready": False,
            "missing_fields": list(DATASET_MANIFEST_REQUIRED_FIELDS),
            "errors": ["payload_not_dict"],
            "data_source": {},
            "is_real_data": False,
        }

    raw_stage_name = str(
        payload.get("stage_name", "") or payload.get("stage", "") or ""
    ).strip()
    stage_name = resolve_stage_name(raw_stage_name, "") if raw_stage_name else ""
    expected_stage = _resolve_manifest_expected_stage(
        current_stage=current_stage,
        manifest_stage=stage_name,
    )
    artifact_scope_id = _infer_artifact_scope_id_from_manifest_payload(payload)
    raw_stage_artifact_dir = str(payload.get("stage_artifact_dir", "") or "").strip()
    mirrored_to_root = payload.get("mirrored_to_root")
    strict_stage2_contract = (
        _resolve_manifest_expected_stage(
            current_stage=current_stage,
            manifest_stage=stage_name,
        )
        or stage_name
    ) == "stage2_real_dataset_validation"
    canonical_artifact_paths = _normalize_canonical_artifact_paths(
        payload.get("canonical_artifact_paths"),
        required_keys=(
            "metrics_json",
            "dataset_manifest_json",
            "run_manifest_json",
            "report_md",
        ),
        strict_paths=strict_stage2_contract,
    )
    raw_data_source = payload.get("data_source")
    data_source = raw_data_source if isinstance(raw_data_source, dict) else {}
    if not data_source:
        # Preserve legacy top-level hints for diagnostics, but require the
        # canonical nested object for the manifest to pass validation.
        data_source = {
            "source": payload.get("source", ""),
            "dataset_name": payload.get("dataset_name", "") or payload.get("name", ""),
            "dataset_id": payload.get("dataset_id", "") or payload.get("openml_data_id", ""),
            "url": payload.get("url", "") or payload.get("openml_url", ""),
            "version": payload.get("version", ""),
            "citation": payload.get("citation", ""),
            "is_synthetic": payload.get("is_synthetic"),
            "num_samples": payload.get("num_samples"),
        }
    source = str(data_source.get("source", "") or "").strip()
    source_lower = source.lower()
    dataset_name = str(
        data_source.get("dataset_name", "") or data_source.get("name", "") or ""
    ).strip()
    provenance_values = [
        str(data_source.get(field, "") or "").strip()
        for field in DATA_SOURCE_PROVENANCE_FIELDS
    ]
    is_real_data = _resolve_manifest_is_real_data(payload, data_source)
    synthetic_provenance_values = [
        str(data_source.get("description", "") or "").strip(),
        str(data_source.get("provenance_note", "") or "").strip(),
        str(data_source.get("generation_method", "") or "").strip(),
    ]
    synthetic_source = (
        data_source.get("is_synthetic") is True
        or source_lower in {
            "synthetic",
            "synthetic_data",
            "generated",
            "mock",
            "placeholder",
        }
    )
    has_provenance_detail = any(provenance_values) or (
        synthetic_source and any(synthetic_provenance_values)
    )

    missing_fields = [
        field for field in DATASET_MANIFEST_REQUIRED_FIELDS if field not in payload
    ]
    errors: list[str] = []
    if not stage_name:
        errors.append("stage_name_missing_or_invalid")
    elif expected_stage and stage_name != expected_stage:
        errors.append(f"stage_name_mismatch:{stage_name}->{expected_stage}")

    stage_artifact_dir = _resolve_manifest_stage_artifact_dir(
        raw_stage_artifact_dir,
        stage_name=stage_name,
        expected_stage=expected_stage,
        artifact_scope_id=artifact_scope_id,
    )
    allowed_stage_dirs = _allowed_stage_artifact_dirs(
        stage_name or expected_stage or "stage1_basic_validation",
        artifact_scope_id=artifact_scope_id,
    )
    if raw_stage_artifact_dir and stage_artifact_dir not in allowed_stage_dirs:
        errors.append(f"stage_artifact_dir_mismatch:{stage_artifact_dir}")

    if not isinstance(mirrored_to_root, bool):
        errors.append("mirrored_to_root_missing_or_not_bool")
    elif not mirrored_to_root:
        errors.append("mirrored_to_root_false")

    path_validation = _validate_canonical_artifact_paths(
        canonical_artifact_paths,
        required_keys=(
            "metrics_json",
            "dataset_manifest_json",
            "run_manifest_json",
            "report_md",
        ),
        artifact_scope_id=artifact_scope_id,
        strict_paths=strict_stage2_contract,
    )
    errors.extend(path_validation["errors"])

    if not isinstance(raw_data_source, dict):
        errors.append("data_source_not_object")
    if not source or source.lower() == "unknown":
        errors.append("data_source_missing")
    if not dataset_name:
        errors.append("data_source_dataset_name_missing")
    if not has_provenance_detail:
        errors.append("data_source_provenance_missing")
    if not isinstance(is_real_data, bool):
        errors.append("is_real_data_missing_or_not_bool")
    elif is_real_data and data_source.get("is_synthetic") is True:
        errors.append("is_real_data_conflicts_with_is_synthetic")

    effective_stage = expected_stage or stage_name
    if effective_stage in REAL_DATA_REQUIRED_STAGES:
        if is_real_data is not True:
            errors.append(f"{effective_stage}_requires_real_data")
        synthetic_flag = data_source.get("is_synthetic")
        if synthetic_flag is True or source_lower in {
            "synthetic",
            "synthetic_data",
            "generated",
            "mock",
            "placeholder",
        }:
            errors.append(f"{effective_stage}_rejects_synthetic_data")

    stage2_selection_validation = {
        "ready": True,
        "errors": [],
        "plan_output_path": "",
        "selected_candidate": {},
    }
    if effective_stage == "stage2_real_dataset_validation":
        stage2_selection_validation = _validate_stage2_selected_candidate_alignment(
            payload,
            data_source=data_source,
            stage_artifact_dir=stage_artifact_dir,
            artifact_scope_id=artifact_scope_id,
        )
        errors.extend(stage2_selection_validation.get("errors", []))

    return {
        "present": True,
        "ready": len(errors) == 0,
        "missing_fields": missing_fields,
        "errors": errors,
        "stage_name": stage_name,
        "artifact_scope_id": artifact_scope_id,
        "stage_artifact_dir": stage_artifact_dir,
        "mirrored_to_root": bool(mirrored_to_root)
        if isinstance(mirrored_to_root, bool)
        else False,
        "canonical_artifact_paths": canonical_artifact_paths
        if isinstance(canonical_artifact_paths, dict)
        else {},
        "data_source": data_source if isinstance(data_source, dict) else {},
        "has_data_source": bool(source and source.lower() != "unknown"),
        "data_source_dataset_name": dataset_name,
        "has_data_source_provenance": has_provenance_detail,
        "is_real_data": bool(is_real_data) if isinstance(is_real_data, bool) else False,
        "selection_plan_path": str(
            stage2_selection_validation.get("plan_output_path", "") or ""
        ).strip(),
        "fixed_candidate_validation_ready": bool(
            stage2_selection_validation.get("ready", True)
        ),
        "selected_candidate": (
            stage2_selection_validation.get("selected_candidate", {})
            if isinstance(stage2_selection_validation.get("selected_candidate", {}), dict)
            else {}
        ),
    }


def validate_run_manifest_payload(
    payload: Any,
    *,
    current_stage: Any | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {
            "present": False,
            "ready": False,
            "missing_fields": list(RUN_MANIFEST_REQUIRED_FIELDS),
            "errors": ["payload_not_dict"],
        }

    raw_stage_name = str(
        payload.get("stage_name", "") or payload.get("stage", "") or ""
    ).strip()
    stage_name = resolve_stage_name(raw_stage_name, "") if raw_stage_name else ""
    expected_stage = _resolve_manifest_expected_stage(
        current_stage=current_stage,
        manifest_stage=stage_name,
    )
    artifact_scope_id = _infer_artifact_scope_id_from_manifest_payload(payload)
    raw_stage_artifact_dir = str(payload.get("stage_artifact_dir", "") or "").strip()
    mirrored_to_root = payload.get("mirrored_to_root")
    strict_stage2_contract = (
        _resolve_manifest_expected_stage(
            current_stage=current_stage,
            manifest_stage=stage_name,
        )
        or stage_name
    ) == "stage2_real_dataset_validation"
    canonical_artifact_paths = _normalize_canonical_artifact_paths(
        payload.get("canonical_artifact_paths"),
        required_keys=(
            "metrics_json",
            "dataset_manifest_json",
            "run_manifest_json",
            "report_md",
        ),
        strict_paths=strict_stage2_contract,
    )
    package_changes = payload.get("package_changes")
    install_log = payload.get("install_log")
    code_entrypoints = payload.get("code_entrypoints")
    normalized_code_entrypoints = _normalize_code_entrypoint_paths(code_entrypoints)
    final_status = str(payload.get("final_status", "") or "").strip()

    missing_fields = [
        field for field in RUN_MANIFEST_REQUIRED_FIELDS if field not in payload
    ]
    errors: list[str] = []
    if not stage_name:
        errors.append("stage_name_missing_or_invalid")
    elif expected_stage and stage_name != expected_stage:
        errors.append(f"stage_name_mismatch:{stage_name}->{expected_stage}")

    stage_artifact_dir = _resolve_manifest_stage_artifact_dir(
        raw_stage_artifact_dir,
        stage_name=stage_name,
        expected_stage=expected_stage,
        artifact_scope_id=artifact_scope_id,
    )
    allowed_stage_dirs = _allowed_stage_artifact_dirs(
        stage_name or expected_stage or "stage1_basic_validation",
        artifact_scope_id=artifact_scope_id,
    )
    if raw_stage_artifact_dir and stage_artifact_dir not in allowed_stage_dirs:
        errors.append(f"stage_artifact_dir_mismatch:{stage_artifact_dir}")

    if not isinstance(mirrored_to_root, bool):
        errors.append("mirrored_to_root_missing_or_not_bool")
    elif not mirrored_to_root:
        errors.append("mirrored_to_root_false")

    path_validation = _validate_canonical_artifact_paths(
        canonical_artifact_paths,
        required_keys=(
            "metrics_json",
            "dataset_manifest_json",
            "run_manifest_json",
            "report_md",
        ),
        artifact_scope_id=artifact_scope_id,
        strict_paths=strict_stage2_contract,
    )
    errors.extend(path_validation["errors"])

    effective_stage = expected_stage or stage_name
    if not isinstance(package_changes, list):
        errors.append("package_changes_missing_or_not_list")
    if install_log is not None and not isinstance(install_log, (str, list)):
        errors.append("install_log_invalid_type")
    if not normalized_code_entrypoints:
        errors.append("code_entrypoints_missing_or_empty")
    elif artifact_scope_id:
        stage_generated_dir = build_stage_generated_dir(
            effective_stage or stage_name or expected_stage or "stage1_basic_validation",
            artifact_scope_id=artifact_scope_id,
        ).rstrip("/")
        for entrypoint in normalized_code_entrypoints:
            normalized_entrypoint = str(entrypoint or "").strip().replace("\\", "/")
            if not normalized_entrypoint:
                continue
            if not normalized_entrypoint.startswith(f"{stage_generated_dir}/"):
                errors.append(
                    f"code_entrypoint_outside_stage_generated_dir:{normalized_entrypoint}"
                )
    if not final_status:
        errors.append("final_status_missing")

    stage_evidence_validation = validate_stage_run_manifest_evidence(
        payload,
        stage_name=effective_stage,
    )
    errors.extend(stage_evidence_validation.get("errors", []))
    validation_metadata = _validate_run_manifest_validation_metadata(
        _normalize_run_manifest_validation_payload(
            payload,
            stage_name=effective_stage,
        ),
        stage_name=effective_stage,
    )
    errors.extend(validation_metadata.get("errors", []))

    return {
        "present": True,
        "ready": len(errors) == 0,
        "missing_fields": missing_fields,
        "errors": errors,
        "stage_name": stage_name,
        "artifact_scope_id": artifact_scope_id,
        "stage_artifact_dir": stage_artifact_dir,
        "mirrored_to_root": bool(mirrored_to_root)
        if isinstance(mirrored_to_root, bool)
        else False,
        "canonical_artifact_paths": canonical_artifact_paths
        if isinstance(canonical_artifact_paths, dict)
        else {},
        "package_changes": package_changes if isinstance(package_changes, list) else [],
        "install_log": install_log,
        "code_entrypoints": normalized_code_entrypoints,
        "final_status": final_status,
        "stage_evidence_required_fields": stage_evidence_validation.get(
            "required_fields", []
        ),
        "stage_evidence_missing_fields": stage_evidence_validation.get(
            "missing_fields", []
        ),
        "stage_evidence_ready": stage_evidence_validation.get("ready", False),
        "stage_evidence": stage_evidence_validation.get("stage_evidence", {}),
        "validation_required_fields": validation_metadata.get("required_fields", []),
        "validation_missing_fields": validation_metadata.get("missing_fields", []),
        "validation_ready": validation_metadata.get("ready", False),
        "validation": validation_metadata.get("validation", {}),
    }


def build_stage_artifact_validation_contract(stage: Any) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    return {
        "contract_version": ARTIFACT_VALIDATION_CONTRACT_VERSION,
        "stage": normalized_stage,
        "dataset_manifest_contract": {
            "required_fields": list(DATASET_MANIFEST_REQUIRED_FIELDS),
            "data_source_required_fields": list(DATA_SOURCE_REQUIRED_FIELDS),
            "data_source_provenance_fields": list(DATA_SOURCE_PROVENANCE_FIELDS),
            "requires_real_data": normalized_stage in REAL_DATA_REQUIRED_STAGES,
            "notes": list(_DATASET_MANIFEST_STAGE_NOTES.get(normalized_stage, ())),
        },
        "run_manifest_contract": {
            "required_fields": list(RUN_MANIFEST_REQUIRED_FIELDS),
            "stage_evidence_fields": list(
                STAGE_RUN_MANIFEST_EVIDENCE_FIELDS.get(normalized_stage, ())
            ),
            "evidence_field_contracts": _build_stage_evidence_field_contracts(
                normalized_stage
            ),
            "validation_capture": _build_validation_capture_contract(normalized_stage),
            "notes": list(_RUN_MANIFEST_STAGE_NOTES.get(normalized_stage, ())),
        },
        "evidence_rows_contract": _build_evidence_rows_contract(normalized_stage),
        "notes": _build_global_artifact_validation_notes(normalized_stage),
    }


def get_stage_run_manifest_evidence_fields(stage: Any) -> tuple[str, ...]:
    normalized = resolve_stage_name(stage, "")
    if not normalized:
        return ()
    contract = build_stage_artifact_validation_contract(normalized)
    run_manifest_contract = contract.get("run_manifest_contract", {})
    fields = (
        run_manifest_contract.get("stage_evidence_fields", [])
        if isinstance(run_manifest_contract, dict)
        else []
    )
    return tuple(str(item).strip() for item in fields if str(item).strip())


def get_stage_run_manifest_validation_fields(stage: Any) -> tuple[str, ...]:
    normalized = resolve_stage_name(stage, "")
    if not normalized:
        return ()
    contract = build_stage_artifact_validation_contract(normalized)
    run_manifest_contract = contract.get("run_manifest_contract", {})
    validation_capture = (
        run_manifest_contract.get("validation_capture", {})
        if isinstance(run_manifest_contract, dict)
        else {}
    )
    fields = (
        validation_capture.get("manifest_required_fields", [])
        if isinstance(validation_capture, dict)
        else []
    )
    return tuple(str(item).strip() for item in fields if str(item).strip())


def _read_payload_mapping_at_location(payload: Any, location: str) -> dict[str, Any]:
    normalized_location = str(location or "").strip()
    if not normalized_location or not isinstance(payload, dict):
        return {}

    current: Any = payload
    for part in normalized_location.split("."):
        key = str(part).strip()
        if not key or not isinstance(current, dict) or key not in current:
            return {}
        current = current.get(key)
    return dict(current) if isinstance(current, dict) else {}


def _read_first_payload_mapping_from_locations(
    payload: Any,
    locations: list[str] | tuple[str, ...],
) -> dict[str, Any]:
    for location in locations:
        value = _read_payload_mapping_at_location(payload, str(location).strip())
        if value:
            return value
    return {}


def _build_validation_capture_contract(stage: str) -> dict[str, Any]:
    location = _VALIDATION_CAPTURE_LOCATIONS.get(stage, "")
    validator_read_locations = list(_VALIDATION_CAPTURE_READ_LOCATIONS.get(stage, ()))
    if not location:
        return {
            "location": "",
            "validator_read_locations": validator_read_locations,
            "required_fields": [],
            "manifest_required_fields": [],
            "required_values": [],
            "enforced_by": _VALIDATION_CAPTURE_ENFORCEMENT.get(stage, "none"),
            "notes": [],
        }

    if stage in {"stage1_basic_validation", "stage2_real_dataset_validation"}:
        required_fields = list(_COMMON_VALIDATION_CAPTURE_FIELDS)
        manifest_required_fields: list[str] = []
    else:
        required_fields = list(
            STAGE_RUN_MANIFEST_VALIDATION_FIELDS.get(
                stage,
                _COMMON_VALIDATION_CAPTURE_FIELDS,
            )
        )
        manifest_required_fields = list(required_fields)

    return {
        "location": location,
        "validator_read_locations": validator_read_locations,
        "required_fields": required_fields,
        "manifest_required_fields": manifest_required_fields,
        "required_values": [
            "validator_status='passed'",
            "validator_exit_code=0",
        ]
        if required_fields
        else [],
        "enforced_by": _VALIDATION_CAPTURE_ENFORCEMENT.get(stage, "none"),
        "notes": _build_validation_capture_notes(stage),
    }


def _build_stage_evidence_field_contracts(stage: str) -> dict[str, dict[str, Any]]:
    if stage == "stage2_real_dataset_validation":
        return {
            "stage2_artifact_validation": {
                "location": "stage_evidence.stage2_artifact_validation",
                "validator_read_locations": [
                    "stage_evidence.stage2_artifact_validation",
                ],
                "required_fields": list(_COMMON_VALIDATION_CAPTURE_FIELDS),
                "required_values": [
                    "validator_status='passed'",
                    "validator_exit_code=0",
                ],
                "notes": [
                    "Keep Stage 2 validator evidence flat under stage_evidence.",
                ],
            },
            "hypothesis_faithful_validation": {
                "location": "stage_evidence.hypothesis_faithful_validation",
                "validator_read_locations": [
                    "stage_evidence.hypothesis_faithful_validation",
                ],
                "required_fields": [
                    "status",
                    "core_hypothesis_components",
                    "executed_components",
                    "missing_critical_components",
                    "proxy_or_placeholder_components",
                    "evidence",
                    "summary",
                ],
                "nested_required_fields": {
                    "evidence": ["entrypoints", "metrics"],
                },
                "required_values": [
                    "status in {'passed','failed_method_faithfulness'}",
                    "missing_critical_components=[] when status='passed'",
                    "proxy_or_placeholder_components=[] when status='passed'",
                ],
                "notes": [
                    "Every core_hypothesis_components item must also appear in executed_components.",
                    "Use status='failed_method_faithfulness' with explicit missing/proxy lists when the runnable path is still truthful but not yet hypothesis-faithful.",
                ],
            },
        }
    if stage == "stage3_systematic_tuning":
        return {
            "tuning_history": {
                "location": "stage_evidence.tuning_history",
                "validator_read_locations": [
                    "stage_evidence.tuning_history",
                    "tuning_history",
                ],
                "allowed_shapes": [
                    "non-empty list with numeric trial rows",
                    "non-empty dict with positive runs/trials/attempts/searches",
                ],
            },
            "best_config": {
                "location": "stage_evidence.best_config",
                "validator_read_locations": [
                    "stage_evidence.best_config",
                    "best_config",
                ],
                "allowed_shapes": [
                    "non-empty dict with named parameters or nested numeric metrics",
                ],
            },
            "baseline_comparison": {
                "location": "stage_evidence.baseline_comparison",
                "validator_read_locations": [
                    "stage_evidence.baseline_comparison",
                    "baseline_comparison",
                ],
                "required_fields": [
                    "candidate_origin",
                    "baseline_origin",
                ],
                "required_values": [
                    "candidate_origin in {measured_real_experiment, literature_reference}",
                    "baseline_origin in {measured_real_experiment, literature_reference}",
                ],
                "notes": [
                    "Keep provenance for both compared numbers through run refs or citations.",
                ],
            },
        }
    if stage == "stage4_research_exploration":
        return {
            "exploration_manifest": {
                "location": "stage_evidence.exploration_manifest",
                "validator_read_locations": [
                    "stage_evidence.exploration_manifest",
                    "exploration_manifest",
                ],
                "allowed_shapes": [
                    "non-empty dict with a concrete exploration descriptor",
                ],
                "notes": [
                    "Pure tuning-only descriptors do not satisfy Stage 4 exploration.",
                ],
            },
            "novelty_note": {
                "location": "stage_evidence.novelty_note",
                "validator_read_locations": [
                    "stage_evidence.novelty_note",
                    "novelty_note",
                ],
                "allowed_shapes": [
                    "non-empty string or dict with a non-empty summary",
                ],
                "notes": [
                    "Do not leave novelty_note as placeholder-only text.",
                ],
            },
            "multi_dataset_validation": {
                "location": "stage_evidence.multi_dataset_validation",
                "validator_read_locations": [
                    "stage_evidence.multi_dataset_validation",
                    "multi_dataset_validation",
                ],
                "allowed_shapes": [
                    "non-empty list with dataset identifiers and numeric metrics",
                ],
            },
        }
    if stage == "stage5_component_ablation":
        return {
            "ablation_table": {
                "location": "stage_evidence.ablation_table",
                "validator_read_locations": [
                    "stage_evidence.ablation_table",
                    "ablation_table",
                ],
                "allowed_shapes": [
                    "non-empty list with component/name plus numeric metric fields",
                ],
            },
            "component_comparison": {
                "location": "stage_evidence.component_comparison",
                "validator_read_locations": [
                    "stage_evidence.component_comparison",
                    "component_comparison",
                ],
                "allowed_shapes": [
                    "non-empty dict keyed by component with numeric signal or summary",
                ],
            },
            "controlled_fairness_check": {
                "location": "stage_evidence.controlled_fairness_check",
                "validator_read_locations": [
                    "stage_evidence.controlled_fairness_check",
                    "controlled_fairness_check",
                ],
                "required_fields": [
                    "same_dataset",
                    "same_budget",
                    "summary",
                ],
                "required_values": [
                    "same_dataset=true",
                    "same_budget=true",
                ],
            },
        }
    return {}


def _build_global_artifact_validation_notes(stage: str) -> list[str]:
    notes = [
        "Use canonical_artifact_paths keys only: metrics_json, dataset_manifest_json, run_manifest_json, report_md.",
        "Do not use legacy canonical_artifact_paths aliases such as metrics, dataset_manifest, run_manifest, or report.",
    ]
    if stage == "stage1_basic_validation":
        notes.append(
            "Stage 1 validation capture remains an explicit artifact-validation-summary expectation under validation even though STAGE_RUN_MANIFEST_VALIDATION_FIELDS does not currently list Stage 1."
        )
    if stage == "stage2_real_dataset_validation":
        notes.append(
            "Stage 2 stage_evidence must stay flat under stage_evidence without a stage2_real_dataset_validation wrapper."
        )
    return notes


def _build_evidence_rows_contract(stage: str) -> dict[str, Any]:
    required_row_types = list(
        STAGE_EVIDENCE_ROWS_REQUIRED_ROW_TYPES.get(stage, ())
    )
    row_type_contracts = {
        row_type: {
            "required_fields": list(
                EVIDENCE_ROW_TYPE_REQUIRED_FIELDS.get(row_type, ())
            ),
        }
        for row_type in required_row_types
    }
    return {
        "schema_version": "evidence_rows_contract_v1",
        "payload_schema_version": EVIDENCE_ROWS_SCHEMA_VERSION,
        "path": build_stage_evidence_rows_path(stage),
        "required": bool(required_row_types),
        "stage_row_types": required_row_types,
        "common_required_fields": list(EVIDENCE_ROW_COMMON_REQUIRED_FIELDS),
        "row_type_contracts": row_type_contracts,
        "host_final_defaults": {
            "host_claimability_tier": "diagnostic_only",
            "recommended_usage": "diagnostic_only",
            "promotion_status": "unreviewed",
            "retain_for_diagnostics": True,
        },
        "allowed_host_claimability_tier_values": list(HOST_CLAIMABILITY_TIER_VALUES),
        "allowed_recommended_usage_values": list(
            EVIDENCE_ROW_RECOMMENDED_USAGE_VALUES
        ),
        "allowed_promotion_status_values": list(
            EVIDENCE_ROW_PROMOTION_STATUS_VALUES
        ),
        "notes": (
            [
                "Evidence rows are stage-local sidecars, not canonical root artifacts.",
                "Non-metric rows must not fabricate metric or comparison metadata.",
                "Host-final claimability and promotion fields are scaffolded here and will be overwritten by host-side promotion logic later.",
            ]
            if required_row_types
            else ["No first-round evidence-row row-family contract is required for this stage yet."]
        ),
    }


def _build_validation_capture_notes(stage: str) -> list[str]:
    if stage == "stage1_basic_validation":
        return [
            "This reflects the current summary-level Stage 1 validator/report expectation.",
        ]
    if stage == "stage2_real_dataset_validation":
        return [
            "Stage 2 keeps validator metadata under stage_evidence.stage2_artifact_validation.",
        ]
    if stage in {
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    }:
        return [
            "Later-stage validator metadata stays at top-level run_manifest.validation.",
        ]
    return []


def _allowed_stage_artifact_dirs(
    stage: Any,
    *,
    artifact_scope_id: str = "",
) -> set[str]:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    allowed = {build_stage_artifact_dir(normalized_stage)}
    if artifact_scope_id:
        allowed.add(
            build_stage_artifact_dir(
                normalized_stage,
                artifact_scope_id=artifact_scope_id,
            )
        )
    if normalized_stage == "completed":
        allowed.update(
            {
                ROOT_RESULTS_DIR,
                LEGACY_RESULTS_DIR,
                PROJECT_ROOT_DIR,
            }
        )
        if artifact_scope_id:
            allowed.add(
                build_experiment_results_dir(artifact_scope_id=artifact_scope_id)
            )
    return {str(item).strip() for item in allowed if str(item).strip()}


def _normalize_run_manifest_validation_payload(
    payload: Any,
    *,
    stage_name: Any,
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(stage_name, "")
    if not normalized_stage or not isinstance(payload, dict):
        return {}

    contract = build_stage_artifact_validation_contract(normalized_stage)
    run_manifest_contract = contract.get("run_manifest_contract", {})
    validation_capture = (
        run_manifest_contract.get("validation_capture", {})
        if isinstance(run_manifest_contract, dict)
        else {}
    )
    validator_read_locations = (
        validation_capture.get("validator_read_locations", [])
        if isinstance(validation_capture, dict)
        else []
    )
    value = {}
    if normalized_stage == "stage2_real_dataset_validation":
        value = _read_first_payload_mapping_from_locations(
            payload,
            [
                str(item).strip()
                for item in validator_read_locations
                if str(item).strip()
            ],
        )
        if not value and isinstance(payload.get("validation", {}), dict):
            value = payload.get("validation", {})
    else:
        value = (
            payload.get("validation", {})
            if isinstance(payload.get("validation", {}), dict)
            else {}
        )
        if not value:
            value = _read_first_payload_mapping_from_locations(
                payload,
                [
                    str(item).strip()
                    for item in validator_read_locations
                    if str(item).strip()
                ],
            )
    if (
        not value
        and normalized_stage
        in {
            "stage3_systematic_tuning",
            "stage4_research_exploration",
            "stage5_component_ablation",
        }
        and isinstance(payload, dict)
    ):
        stage_evidence = (
            payload.get("stage_evidence", {})
            if isinstance(payload.get("stage_evidence", {}), dict)
            else {}
        )
        legacy_value = (
            stage_evidence.get("validation", {})
            if isinstance(stage_evidence.get("validation", {}), dict)
            else {}
        )
        if legacy_value:
            value = legacy_value
    if not value:
        return {}

    if normalized_stage == "stage2_real_dataset_validation":
        normalized_value = _normalize_stage2_artifact_validation_value(
            value,
            stage_name=normalized_stage,
        )
        return normalized_value if isinstance(normalized_value, dict) else {}

    return dict(value)


def _validate_run_manifest_validation_metadata(
    value: Any,
    *,
    stage_name: Any,
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(stage_name, "")
    required_fields = list(get_stage_run_manifest_validation_fields(normalized_stage))
    if not required_fields:
        return {
            "ready": True,
            "required_fields": [],
            "missing_fields": [],
            "errors": [],
            "validation": value if isinstance(value, dict) else {},
        }

    if not isinstance(value, dict):
        return {
            "ready": False,
            "required_fields": required_fields,
            "missing_fields": list(required_fields),
            "errors": [f"{normalized_stage}_validation_missing_or_not_dict"],
            "validation": {},
        }

    normalized_value = dict(value)
    missing_fields: list[str] = []
    errors: list[str] = []
    for field_name in required_fields:
        if field_name not in normalized_value:
            missing_fields.append(field_name)
            errors.append(f"{normalized_stage}_validation_missing_{field_name}")
            continue

        field_value = normalized_value.get(field_name)
        if field_name == "validator_exit_code":
            continue
        if not str(field_value or "").strip():
            missing_fields.append(field_name)
            errors.append(f"{normalized_stage}_validation_empty_{field_name}")

    validator_status = str(
        normalized_value.get("validator_status", "") or ""
    ).strip().lower()
    if validator_status and validator_status != "passed":
        errors.append(f"{normalized_stage}_validation_validator_status_not_passed")

    validator_exit_code = normalized_value.get("validator_exit_code", None)
    try:
        normalized_exit_code = int(validator_exit_code)
    except Exception:
        normalized_exit_code = None
    if normalized_exit_code != 0:
        errors.append(f"{normalized_stage}_validation_validator_exit_code_not_zero")

    return {
        "ready": len(errors) == 0,
        "required_fields": required_fields,
        "missing_fields": missing_fields,
        "errors": errors,
        "validation": normalized_value,
    }


def validate_stage_run_manifest_evidence(
    payload: Any,
    *,
    stage_name: Any,
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(stage_name, "")
    required_fields = list(get_stage_run_manifest_evidence_fields(normalized_stage))
    if not required_fields:
        return {
            "ready": True,
            "required_fields": [],
            "missing_fields": [],
            "errors": [],
            "stage_evidence": {},
        }

    if not isinstance(payload, dict):
        return {
            "ready": False,
            "required_fields": required_fields,
            "missing_fields": list(required_fields),
            "errors": [f"{normalized_stage}_stage_evidence_payload_not_dict"],
            "stage_evidence": {},
        }

    stage_evidence = _normalize_stage_evidence_payload(
        payload,
        stage_name=normalized_stage,
    )
    extracted: dict[str, Any] = {}
    missing_fields: list[str] = []
    errors: list[str] = []
    top_level_payload = payload if isinstance(payload, dict) else {}
    if normalized_stage == "stage2_real_dataset_validation":
        nested_stage_evidence = stage_evidence.get(normalized_stage)
        if isinstance(nested_stage_evidence, dict):
            errors.append(
                "stage2_real_dataset_validation_nested_stage_evidence_wrapper_not_allowed"
            )

    for field_name in required_fields:
        if (
            normalized_stage == "stage2_real_dataset_validation"
            and field_name in top_level_payload
        ):
            errors.append(
                f"stage2_real_dataset_validation_top_level_{field_name}_not_allowed"
            )
        if field_name in stage_evidence:
            value = stage_evidence.get(field_name)
        elif field_name in top_level_payload:
            value = top_level_payload.get(field_name)
        else:
            value = top_level_payload.get(field_name)
        value = _normalize_stage_evidence_value(
            value,
            field_name=field_name,
            stage_name=normalized_stage,
            payload=payload,
        )
        extracted[field_name] = value
        if not _is_nonempty_stage_evidence_value(field_name, value):
            missing_fields.append(field_name)
            errors.append(f"{normalized_stage}_missing_{field_name}")

    if normalized_stage == "stage2_real_dataset_validation":
        faithful_validation = _validate_stage2_hypothesis_faithful_validation(
            extracted.get("hypothesis_faithful_validation")
        )
        errors.extend(faithful_validation["errors"])

    if normalized_stage == "stage3_systematic_tuning":
        tuning_history_validation = _validate_stage3_tuning_history(
            extracted.get("tuning_history")
        )
        errors.extend(tuning_history_validation["errors"])
        if tuning_history_validation["errors"] and "tuning_history" not in missing_fields:
            missing_fields.append("tuning_history")
        best_config_validation = _validate_stage3_best_config(
            extracted.get("best_config")
        )
        errors.extend(best_config_validation["errors"])
        if best_config_validation["errors"] and "best_config" not in missing_fields:
            missing_fields.append("best_config")
        baseline_validation = _validate_stage3_baseline_comparison(
            extracted.get("baseline_comparison")
        )
        errors.extend(baseline_validation["errors"])
        if baseline_validation["errors"] and "baseline_comparison" not in missing_fields:
            missing_fields.append("baseline_comparison")

    if normalized_stage == "stage4_research_exploration":
        exploration_manifest_validation = _validate_stage4_exploration_manifest(
            extracted.get("exploration_manifest")
        )
        errors.extend(exploration_manifest_validation["errors"])
        if (
            exploration_manifest_validation["errors"]
            and "exploration_manifest" not in missing_fields
        ):
            missing_fields.append("exploration_manifest")
        novelty_validation = _validate_stage4_novelty_note(
            extracted.get("novelty_note")
        )
        errors.extend(novelty_validation["errors"])
        if novelty_validation["errors"] and "novelty_note" not in missing_fields:
            missing_fields.append("novelty_note")
        multi_dataset_validation = _validate_stage4_multi_dataset_validation(
            extracted.get("multi_dataset_validation")
        )
        errors.extend(multi_dataset_validation["errors"])
        if (
            multi_dataset_validation["errors"]
            and "multi_dataset_validation" not in missing_fields
        ):
            missing_fields.append("multi_dataset_validation")

    if normalized_stage == "stage5_component_ablation":
        ablation_table_validation = _validate_stage5_ablation_table(
            extracted.get("ablation_table")
        )
        errors.extend(ablation_table_validation["errors"])
        if ablation_table_validation["errors"] and "ablation_table" not in missing_fields:
            missing_fields.append("ablation_table")
        component_comparison_validation = _validate_stage5_component_comparison(
            extracted.get("component_comparison")
        )
        errors.extend(component_comparison_validation["errors"])
        if (
            component_comparison_validation["errors"]
            and "component_comparison" not in missing_fields
        ):
            missing_fields.append("component_comparison")
        fairness_validation = _validate_stage5_controlled_fairness_check(
            extracted.get("controlled_fairness_check")
        )
        errors.extend(fairness_validation["errors"])
        if (
            fairness_validation["errors"]
            and "controlled_fairness_check" not in missing_fields
        ):
            missing_fields.append("controlled_fairness_check")

    return {
        "ready": len(errors) == 0,
        "required_fields": required_fields,
        "missing_fields": missing_fields,
        "errors": errors,
        "stage_evidence": extracted,
    }


def _evidence_row_field_present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict)):
        return bool(value)
    return True


def _normalize_evidence_row_text(value: Any) -> str:
    return str(value or "").strip()


def _normalize_text_list(value: Any, *, limit: int | None = None) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized = [str(item).strip() for item in value if str(item).strip()]
    if limit is not None:
        return normalized[:limit]
    return normalized


def _normalize_evidence_row_payload_container(
    payload: Any,
) -> tuple[dict[str, Any], list[Any], list[str]]:
    if isinstance(payload, list):
        return {}, list(payload), []
    if not isinstance(payload, dict):
        return {}, [], ["payload_not_dict_or_list"]
    rows = payload.get("evidence_rows", payload.get("rows", []))
    if not isinstance(rows, list):
        return payload, [], ["evidence_rows_missing_or_not_list"]
    return payload, list(rows), []


def _normalize_evidence_row(
    row: dict[str, Any],
    *,
    stage_name: str,
    host_defaults: dict[str, Any],
) -> dict[str, Any]:
    normalized = dict(row)
    normalized["row_id"] = _normalize_evidence_row_text(normalized.get("row_id", ""))
    normalized["row_type"] = _normalize_evidence_row_text(
        normalized.get("row_type", "")
    )
    normalized["protocol_id"] = _normalize_evidence_row_text(
        normalized.get("protocol_id", "")
    )
    normalized["source_stage"] = _normalize_evidence_row_text(
        normalized.get("source_stage", "")
    ) or stage_name
    normalized["source_artifact"] = _normalize_evidence_row_text(
        normalized.get("source_artifact", "")
    )
    normalized["host_claimability_tier"] = _normalize_evidence_row_text(
        normalized.get(
            "host_claimability_tier",
            host_defaults.get("host_claimability_tier", ""),
        )
    )
    normalized["recommended_usage"] = _normalize_evidence_row_text(
        normalized.get(
            "recommended_usage",
            host_defaults.get("recommended_usage", ""),
        )
    )
    normalized["promotion_status"] = _normalize_evidence_row_text(
        normalized.get(
            "promotion_status",
            host_defaults.get("promotion_status", ""),
        )
    )
    if "retain_for_diagnostics" not in normalized:
        normalized["retain_for_diagnostics"] = bool(
            host_defaults.get("retain_for_diagnostics", True)
        )
    return normalized


def _validate_evidence_row_by_type(
    row: dict[str, Any],
    *,
    row_index: int,
    stage_name: str,
    row_type_contracts: dict[str, Any],
) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    promotion_blockers: list[str] = []
    row_type = _normalize_evidence_row_text(row.get("row_type", ""))
    required_fields = (
        row_type_contracts.get(row_type, {}).get("required_fields", [])
        if isinstance(row_type_contracts.get(row_type, {}), dict)
        else []
    )
    comparison_metadata_fields = {
        "comparison_group_id",
        "baseline_id",
        "variant_id",
        "fairness_note",
    }
    for field_name in required_fields:
        value = row.get(field_name)
        if not _evidence_row_field_present(value):
            issue = (
                f"{stage_name}_evidence_rows_row_{row_index}_{row_type}_missing_{field_name}"
            )
            if row_type == "paired_row" and field_name in comparison_metadata_fields:
                promotion_blockers.append(issue)
            else:
                errors.append(issue)

    if "metric_value" in required_fields:
        metric_value = row.get("metric_value")
        if not isinstance(metric_value, (int, float)) or isinstance(metric_value, bool):
            errors.append(
                f"{stage_name}_evidence_rows_row_{row_index}_{row_type}_metric_value_not_numeric"
            )
    if "target_count" in required_fields:
        target_count = row.get("target_count")
        if not isinstance(target_count, int) or isinstance(target_count, bool):
            errors.append(
                f"{stage_name}_evidence_rows_row_{row_index}_{row_type}_target_count_not_int"
            )
        elif target_count < 0:
            errors.append(
                f"{stage_name}_evidence_rows_row_{row_index}_{row_type}_target_count_negative"
            )
    if "source_stage" in row:
        normalized_source_stage = resolve_stage_name(
            row.get("source_stage", ""),
            stage_name,
        )
        if normalized_source_stage != stage_name:
            errors.append(
                f"{stage_name}_evidence_rows_row_{row_index}_{row_type}_source_stage_mismatch"
            )
    return errors, promotion_blockers


def _ordered_text_marker_matches(text_blob: str, markers: tuple[str, ...]) -> list[str]:
    matches: list[str] = []
    for marker in markers:
        normalized_marker = _normalize_evidence_row_text(marker).lower()
        if not normalized_marker or normalized_marker in matches:
            continue
        if normalized_marker in text_blob:
            matches.append(normalized_marker)
    return matches


def _runtime_claimability_markers(
    validation_design_review: dict[str, Any],
) -> dict[str, tuple[str, ...]]:
    method_contract = (
        validation_design_review.get("method_contract", {})
        if isinstance(validation_design_review.get("method_contract", {}), dict)
        else {}
    )
    engineering_preflight_policy = (
        validation_design_review.get("engineering_preflight_policy", {})
        if isinstance(validation_design_review.get("engineering_preflight_policy", {}), dict)
        else {}
    )
    forbidden_substitutions = [
        item.lower()
        for item in _normalize_text_list(
            method_contract.get("forbidden_substitutions", []),
            limit=16,
        )
    ]
    forbidden_shortcuts = [
        item.lower()
        for item in _normalize_text_list(
            method_contract.get("forbidden_shortcuts", []),
            limit=16,
        )
    ]
    substitution_markers: list[str] = []
    shortcut_markers: list[str] = []
    preflight_markers: list[str] = []

    for item in forbidden_substitutions:
        substitution_markers.append(item)
        if "proxy" in item:
            substitution_markers.extend(_EVIDENCE_ROW_PROXY_MARKERS)
        if "artifact-only" in item or "narrative" in item:
            substitution_markers.extend(_EVIDENCE_ROW_ARTIFACT_ONLY_MARKERS)

    for item in forbidden_shortcuts:
        shortcut_markers.append(item)
        if "preflight" in item or "smoke" in item or "bootstrap" in item:
            preflight_markers.extend(_EVIDENCE_ROW_PREFLIGHT_MARKERS)
        if "artifact-only" in item or "report" in item or "narrative" in item:
            shortcut_markers.extend(_EVIDENCE_ROW_ARTIFACT_ONLY_MARKERS)
        if "proxy" in item:
            shortcut_markers.extend(_EVIDENCE_ROW_PROXY_MARKERS)

    if bool(engineering_preflight_policy.get("non_admissible_for_scientific_transition", False)):
        preflight_markers.extend(_EVIDENCE_ROW_PREFLIGHT_MARKERS)

    def _dedupe(values: list[str]) -> tuple[str, ...]:
        ordered: list[str] = []
        for item in values:
            normalized = _normalize_evidence_row_text(item).lower()
            if normalized and normalized not in ordered:
                ordered.append(normalized)
        return tuple(ordered)

    return {
        "substitution_markers": _dedupe(substitution_markers),
        "shortcut_markers": _dedupe(shortcut_markers),
        "preflight_markers": _dedupe(preflight_markers),
    }


def _collect_runtime_claimability_facts(
    *,
    validation_design_review: dict[str, Any],
    runtime_fingerprint: dict[str, Any],
) -> dict[str, Any]:
    method_contract = (
        validation_design_review.get("method_contract", {})
        if isinstance(validation_design_review.get("method_contract", {}), dict)
        else {}
    )
    host_observed = (
        runtime_fingerprint.get("host_observed", {})
        if isinstance(runtime_fingerprint.get("host_observed", {}), dict)
        else {}
    )
    required_runtime_fields = _normalize_text_list(
        method_contract.get("runtime_evidence_required", []),
        limit=16,
    ) or _normalize_text_list(
        runtime_fingerprint.get("critical_runtime_fields", []),
        limit=16,
    )
    missing_critical_fields = _normalize_text_list(
        runtime_fingerprint.get("missing_critical_fields", []),
        limit=16,
    )
    missing_required_runtime_fields = [
        field_name
        for field_name in missing_critical_fields
        if field_name in set(required_runtime_fields)
    ]
    runtime_verification_status = _normalize_evidence_row_text(
        runtime_fingerprint.get("verification_status", "unverified")
    ).lower() or "unverified"
    text_blob = "\n".join(
        item.lower()
        for item in (
            _normalize_evidence_row_text(host_observed.get("entrypoint", "")),
            _normalize_evidence_row_text(host_observed.get("command_line", "")),
        )
        if item
    )
    markers = _runtime_claimability_markers(validation_design_review)
    forbidden_substitution_matches = _ordered_text_marker_matches(
        text_blob,
        markers["substitution_markers"],
    )
    forbidden_shortcut_matches = _ordered_text_marker_matches(
        text_blob,
        markers["shortcut_markers"],
    )
    engineering_preflight_matches = _ordered_text_marker_matches(
        text_blob,
        markers["preflight_markers"],
    )
    proxy_matches = _ordered_text_marker_matches(
        text_blob,
        _EVIDENCE_ROW_PROXY_MARKERS,
    )
    return {
        "runtime_verification_status": runtime_verification_status,
        "required_runtime_fields": required_runtime_fields,
        "missing_required_runtime_fields": missing_required_runtime_fields,
        "host_observed_runtime_verified": runtime_verification_status == "verified",
        "critical_runtime_fields_unverified": bool(
            runtime_verification_status != "verified"
        ),
        "engineering_preflight_only": bool(engineering_preflight_matches),
        "engineering_preflight_matches": engineering_preflight_matches,
        "forbidden_substitution_detected": bool(forbidden_substitution_matches),
        "forbidden_substitution_matches": forbidden_substitution_matches,
        "forbidden_shortcut_detected": bool(forbidden_shortcut_matches),
        "forbidden_shortcut_matches": forbidden_shortcut_matches,
        "proxy_backbone_used_on_scientific_path": bool(proxy_matches),
        "proxy_backbone_matches": proxy_matches,
    }


def _review_facets_not_blocked(review_facets: dict[str, Any]) -> bool:
    if not isinstance(review_facets, dict) or not review_facets:
        return False
    for key, value in review_facets.items():
        if not key.endswith("_verdict") or not isinstance(value, dict):
            continue
        status = _normalize_evidence_row_text(value.get("status", "")).lower()
        if status in {"blocked", "not_assessed", ""}:
            return False
    return True


def _evidence_row_claimability_cap(
    *,
    stage_name: str,
    row_type: str,
) -> str:
    if stage_name == "stage1_basic_validation":
        return "diagnostic_only"
    if row_type in {"parameter_row", "limitation_row"}:
        return "diagnostic_only"
    if row_type in {"trial_row", "cohort_row"}:
        return "appendix_only"
    return "main_text_candidate"


def _apply_claimability_cap(tier: str, *, max_tier: str) -> str:
    ordered = list(_EVIDENCE_ROW_CLAIMABILITY_ORDER)
    normalized_tier = tier if tier in ordered else "diagnostic_only"
    normalized_max = max_tier if max_tier in ordered else "main_text_candidate"
    if ordered.index(normalized_tier) <= ordered.index(normalized_max):
        return normalized_tier
    return normalized_max


def _resolve_row_claimability_tier(
    *,
    validation_design_review: dict[str, Any],
    fact_map: dict[str, bool],
    stage_name: str,
    row_type: str,
) -> str:
    claimability_rules = (
        validation_design_review.get("claimability_rules", {})
        if isinstance(validation_design_review.get("claimability_rules", {}), dict)
        else {}
    )
    precedence = _normalize_text_list(
        claimability_rules.get("precedence", []),
        limit=8,
    ) or [
        "none_if",
        "diagnostic_only_if",
        "appendix_only_if",
        "supporting_only_if",
        "main_text_candidate_requires",
    ]
    default_tier = _normalize_evidence_row_text(
        claimability_rules.get("default", "diagnostic_only")
    ) or "diagnostic_only"
    resolved_tier = default_tier
    for bucket in precedence:
        conditions = _normalize_text_list(claimability_rules.get(bucket, []), limit=12)
        if bucket == "main_text_candidate_requires":
            if conditions and all(bool(fact_map.get(condition, False)) for condition in conditions):
                resolved_tier = "main_text_candidate"
                break
            continue
        if conditions and any(bool(fact_map.get(condition, False)) for condition in conditions):
            if bucket == "none_if":
                resolved_tier = "none"
            elif bucket == "diagnostic_only_if":
                resolved_tier = "diagnostic_only"
            elif bucket == "appendix_only_if":
                resolved_tier = "appendix_only"
            elif bucket == "supporting_only_if":
                resolved_tier = "supporting_only"
            break
    return _apply_claimability_cap(
        resolved_tier,
        max_tier=_evidence_row_claimability_cap(
            stage_name=stage_name,
            row_type=row_type,
        ),
    )


def _default_paper_role_hint(*, stage_name: str, row_type: str) -> str:
    if stage_name == "stage1_basic_validation":
        return "diagnostic_only"
    if row_type in {"parameter_row", "limitation_row"}:
        return "diagnostic_only"
    if row_type in {"trial_row", "cohort_row"}:
        return "appendix"
    return "main"


def _derive_recommended_usage(
    *,
    claimability_tier: str,
    paper_role_hint: str,
) -> str:
    normalized_hint = _normalize_evidence_row_text(paper_role_hint).lower()
    if claimability_tier in {"none", "diagnostic_only"}:
        return "diagnostic_only"
    if claimability_tier == "appendix_only":
        return "appendix"
    if claimability_tier == "supporting_only":
        return "main" if normalized_hint in {"main", "supporting"} else "appendix"
    return "appendix" if normalized_hint == "appendix" else "main"


def _derive_promotion_status(
    *,
    claimability_tier: str,
    recommended_usage: str,
    promotion_blockers: list[str],
) -> str:
    if promotion_blockers or claimability_tier == "none":
        return "rejected_for_claim"
    if recommended_usage == "diagnostic_only":
        return "validated_diagnostic"
    if recommended_usage == "appendix":
        return "validated_appendix"
    return "validated_main_candidate"


def validate_evidence_rows_payload(
    payload: Any,
    *,
    current_stage: Any | None = None,
    validation_design_review: Any | None = None,
    runtime_fingerprint: Any | None = None,
    review_facets: Any | None = None,
) -> dict[str, Any]:
    fallback_stage = resolve_stage_name(current_stage, "stage1_basic_validation")
    container, rows, payload_errors = _normalize_evidence_row_payload_container(payload)
    design_review = (
        validation_design_review if isinstance(validation_design_review, dict) else {}
    )
    fingerprint = runtime_fingerprint if isinstance(runtime_fingerprint, dict) else {}
    normalized_review_facets = (
        review_facets if isinstance(review_facets, dict) else {}
    )
    raw_stage_name = _normalize_evidence_row_text(container.get("stage_name", ""))
    normalized_stage = resolve_stage_name(
        raw_stage_name,
        fallback_stage,
    )
    contract = _build_evidence_rows_contract(normalized_stage)
    required_row_types = [
        str(item).strip()
        for item in contract.get("stage_row_types", [])
        if str(item).strip()
    ]
    row_type_contracts = (
        contract.get("row_type_contracts", {})
        if isinstance(contract.get("row_type_contracts", {}), dict)
        else {}
    )
    host_defaults = (
        contract.get("host_final_defaults", {})
        if isinstance(contract.get("host_final_defaults", {}), dict)
        else {}
    )
    claimability_rules = (
        design_review.get("claimability_rules", {})
        if isinstance(design_review.get("claimability_rules", {}), dict)
        else {}
    )
    missing_required_metadata_tier = _normalize_evidence_row_text(
        claimability_rules.get("missing_required_metadata", "diagnostic_only")
    ) or "diagnostic_only"
    runtime_claimability_facts = _collect_runtime_claimability_facts(
        validation_design_review=design_review,
        runtime_fingerprint=fingerprint,
    )
    errors = list(payload_errors)
    if isinstance(container, dict) and raw_stage_name:
        if resolve_stage_name(raw_stage_name, normalized_stage) != normalized_stage:
            errors.append(f"{normalized_stage}_evidence_rows_stage_name_mismatch")

    normalized_rows: list[dict[str, Any]] = []
    row_records: list[dict[str, Any]] = []
    seen_row_ids: set[str] = set()
    seen_row_types: list[str] = []
    for row_index, raw_row in enumerate(rows):
        if not isinstance(raw_row, dict):
            errors.append(f"{normalized_stage}_evidence_rows_row_{row_index}_not_dict")
            continue
        row = _normalize_evidence_row(
            raw_row,
            stage_name=normalized_stage,
            host_defaults=host_defaults,
        )
        normalized_rows.append(row)
        row_id = _normalize_evidence_row_text(row.get("row_id", ""))
        row_type = _normalize_evidence_row_text(row.get("row_type", ""))
        if row_id:
            if row_id in seen_row_ids:
                errors.append(
                    f"{normalized_stage}_evidence_rows_duplicate_row_id:{row_id}"
                )
            seen_row_ids.add(row_id)
        if row_type:
            seen_row_types.append(row_type)

        for field_name in EVIDENCE_ROW_COMMON_REQUIRED_FIELDS:
            if not _evidence_row_field_present(row.get(field_name)):
                errors.append(
                    f"{normalized_stage}_evidence_rows_row_{row_index}_missing_{field_name}"
                )

        if row_type not in row_type_contracts:
            errors.append(
                f"{normalized_stage}_evidence_rows_row_{row_index}_row_type_not_allowed:{row_type or 'missing'}"
            )
            continue

        row_errors, row_promotion_blockers = _validate_evidence_row_by_type(
            row,
            row_index=row_index,
            stage_name=normalized_stage,
            row_type_contracts=row_type_contracts,
        )
        errors.extend(row_errors)
        row_records.append(
            {
                "row": row,
                "row_index": row_index,
                "row_type": row_type,
                "promotion_blockers": row_promotion_blockers,
            }
        )

    missing_row_types = [
        row_type
        for row_type in required_row_types
        if row_type not in seen_row_types
    ]
    stage_promotion_blockers: list[str] = []
    if normalized_stage == "stage2_real_dataset_validation":
        for row_type in missing_row_types:
            stage_promotion_blockers.append(
                f"{normalized_stage}_evidence_rows_missing_{row_type}"
            )
        if any(
            record.get("row_type") == "paired_row"
            and record.get("promotion_blockers", [])
            for record in row_records
        ):
            stage_promotion_blockers.append(
                f"{normalized_stage}_evidence_rows_comparison_metadata_incomplete"
            )

    promoted_row_ids: list[str] = []
    rejected_row_ids: list[str] = []
    for record in row_records:
        row = record["row"]
        row_type = _normalize_evidence_row_text(record.get("row_type", ""))
        row_promotion_blockers = [
            str(item).strip()
            for item in record.get("promotion_blockers", [])
            if str(item).strip()
        ]
        effective_promotion_blockers = list(row_promotion_blockers)
        if normalized_stage == "stage2_real_dataset_validation" and row_type in {
            "cohort_row",
            "paired_row",
        }:
            effective_promotion_blockers.extend(stage_promotion_blockers)
        effective_promotion_blockers = list(dict.fromkeys(effective_promotion_blockers))

        fact_map = {
            "engineering_preflight_only": bool(
                runtime_claimability_facts.get("engineering_preflight_only", False)
            ),
            "forbidden_substitution_detected": bool(
                runtime_claimability_facts.get("forbidden_substitution_detected", False)
            ),
            "proxy_backbone_used_on_scientific_path": bool(
                runtime_claimability_facts.get(
                    "proxy_backbone_used_on_scientific_path",
                    False,
                )
            ),
            "critical_runtime_fields_unverified": bool(
                runtime_claimability_facts.get(
                    "critical_runtime_fields_unverified",
                    True,
                )
            ),
            "comparison_metadata_incomplete": bool(effective_promotion_blockers),
            "host_observed_runtime_verified": bool(
                runtime_claimability_facts.get("host_observed_runtime_verified", False)
            ),
            "host_derived_review_facets_not_blocked": _review_facets_not_blocked(
                normalized_review_facets
            ),
        }
        claimability_tier = _resolve_row_claimability_tier(
            validation_design_review=design_review,
            fact_map=fact_map,
            stage_name=normalized_stage,
            row_type=row_type,
        )
        if effective_promotion_blockers and claimability_tier not in {
            "none",
            "diagnostic_only",
        }:
            claimability_tier = missing_required_metadata_tier
        # Host owns paper-facing role hints so executor input cannot steer
        # promoted rows between main-text and appendix usage.
        paper_role_hint = _default_paper_role_hint(
            stage_name=normalized_stage,
            row_type=row_type,
        )
        recommended_usage = _derive_recommended_usage(
            claimability_tier=claimability_tier,
            paper_role_hint=paper_role_hint,
        )
        promotion_status = _derive_promotion_status(
            claimability_tier=claimability_tier,
            recommended_usage=recommended_usage,
            promotion_blockers=effective_promotion_blockers,
        )
        retain_for_diagnostics = bool(
            promotion_status == "rejected_for_claim"
            or recommended_usage == "diagnostic_only"
        )
        row["host_claimability_tier"] = claimability_tier
        row["recommended_usage"] = recommended_usage
        row["promotion_status"] = promotion_status
        row["retain_for_diagnostics"] = retain_for_diagnostics
        row["paper_role_hint"] = paper_role_hint
        row["promotion_blockers"] = effective_promotion_blockers
        row["claimability_facts"] = {
            key: value for key, value in fact_map.items() if value
        }
        if promotion_status == "rejected_for_claim":
            rejected_row_ids.append(_normalize_evidence_row_text(row.get("row_id", "")))
        else:
            promoted_row_ids.append(_normalize_evidence_row_text(row.get("row_id", "")))

    return {
        "present": True,
        "ready": len(errors) == 0,
        "stage_name": normalized_stage,
        "schema_version": _normalize_evidence_row_text(
            container.get("schema_version", EVIDENCE_ROWS_SCHEMA_VERSION)
        )
        or EVIDENCE_ROWS_SCHEMA_VERSION,
        "artifact_scope_id": _normalize_evidence_row_text(
            container.get("artifact_scope_id", "")
        ),
        "required_row_types": required_row_types,
        "missing_row_types": missing_row_types,
        "promotion_ready": len(errors) == 0 and bool(
            [item for item in promoted_row_ids if item]
        ),
        "promotion_blockers": stage_promotion_blockers,
        "promoted_row_ids": [item for item in promoted_row_ids if item],
        "rejected_row_ids": [item for item in rejected_row_ids if item],
        "errors": errors,
        "evidence_rows": normalized_rows,
    }


def build_artifact_validation_summary(
    artifacts: dict[str, Any],
    *,
    current_stage: str = "stage1_basic_validation",
    validation_design_review: Any | None = None,
    runtime_fingerprint: Any | None = None,
    review_facets: Any | None = None,
) -> dict[str, Any]:
    artifacts = artifacts if isinstance(artifacts, dict) else {}
    required = [
        "metrics_json",
        "dataset_manifest_json",
        "run_manifest_json",
        "report_md",
    ]
    missing = [name for name in required if not artifacts.get(name)]
    metrics_path = artifacts.get("structured_metrics_json") or artifacts.get("metrics_json", "")
    metrics_info = _load_json_artifact(metrics_path)
    metrics_payload = metrics_info.get("payload") if metrics_info.get("parsed") else {}
    metrics_dict = _extract_metrics_dict(
        metrics_payload if isinstance(metrics_payload, dict) else {}
    )
    has_numeric_metrics = any(
        _metric_value_is_numeric(value) for value in metrics_dict.values()
    )

    dataset_manifest_info = _load_json_artifact(
        artifacts.get("dataset_manifest_json", "")
    )
    dataset_manifest_payload = (
        dataset_manifest_info.get("payload") if dataset_manifest_info.get("parsed") else {}
    )
    dataset_manifest_validation = (
        validate_dataset_manifest_payload(
            dataset_manifest_payload,
            current_stage=current_stage,
        )
        if isinstance(dataset_manifest_payload, dict)
        else {
            "ready": False,
            "errors": ["dataset_manifest.json missing"],
            "has_data_source": False,
            "is_real_data": False,
            "missing_fields": [],
        }
    )
    has_data_source = bool(dataset_manifest_validation.get("has_data_source", False))

    run_manifest_info = _load_json_artifact(artifacts.get("run_manifest_json", ""))
    run_manifest_payload = (
        run_manifest_info.get("payload") if run_manifest_info.get("parsed") else {}
    )
    run_manifest_validation = (
        validate_run_manifest_payload(
            run_manifest_payload,
            current_stage=current_stage,
        )
        if isinstance(run_manifest_payload, dict)
        else {
            "ready": False,
            "errors": ["run_manifest.json missing"],
            "missing_fields": [],
        }
    )

    report_path = artifacts.get("report_md", "")
    report_present = bool(report_path and Path(report_path).exists())
    report_nonempty = False
    if report_present:
        try:
            report_nonempty = bool(Path(report_path).read_text(encoding="utf-8").strip())
        except Exception:
            report_nonempty = False

    schema_errors = []
    invalid: list[str] = []
    if not metrics_info.get("present"):
        schema_errors.append("metrics artifact missing")
    elif not metrics_info.get("parsed"):
        schema_errors.append("metrics artifact unreadable")
        invalid.append("metrics_json")
    elif not has_numeric_metrics:
        schema_errors.append("metrics artifact has no numeric metrics")
        invalid.append("metrics_json")

    if not dataset_manifest_info.get("present"):
        schema_errors.append("dataset_manifest.json missing")
    elif not dataset_manifest_info.get("parsed"):
        schema_errors.append("dataset_manifest.json unreadable")
        invalid.append("dataset_manifest_json")
    elif not dataset_manifest_validation.get("ready", False):
        schema_errors.extend(
            f"dataset_manifest.json {error}"
            for error in dataset_manifest_validation.get("errors", [])
        )
        invalid.append("dataset_manifest_json")

    if not run_manifest_info.get("present"):
        schema_errors.append("run_manifest.json missing")
    elif not run_manifest_info.get("parsed"):
        schema_errors.append("run_manifest.json unreadable")
        invalid.append("run_manifest_json")
    elif not run_manifest_validation.get("ready", False):
        schema_errors.extend(
            f"run_manifest.json {error}"
            for error in run_manifest_validation.get("errors", [])
        )
        invalid.append("run_manifest_json")

    if not report_present:
        schema_errors.append("report.md missing")
    elif not report_nonempty:
        schema_errors.append("report.md empty")
        invalid.append("report_md")

    stage_validator_report = {}
    normalized_current_stage = resolve_stage_name(
        current_stage,
        "stage1_basic_validation",
    )
    if normalized_current_stage in STAGE_VALIDATOR_REPORT_FILENAMES:
        canonical_artifact_paths = {}
        if isinstance(run_manifest_payload.get("canonical_artifact_paths", {}), dict):
            canonical_artifact_paths = run_manifest_payload.get("canonical_artifact_paths", {})
        elif isinstance(dataset_manifest_payload.get("canonical_artifact_paths", {}), dict):
            canonical_artifact_paths = dataset_manifest_payload.get("canonical_artifact_paths", {})
        stage_validator_report = _validate_stage_validator_report(
            run_manifest_validation.get("validation", {}),
            stage_name=normalized_current_stage,
            metrics_payload=metrics_dict,
            freshness_reference_paths=[
                str(canonical_artifact_paths.get("metrics_json", "") or ""),
                str(canonical_artifact_paths.get("dataset_manifest_json", "") or ""),
                str(canonical_artifact_paths.get("run_manifest_json", "") or ""),
                str(canonical_artifact_paths.get("report_md", "") or ""),
            ],
        )
        if stage_validator_report.get("errors"):
            schema_errors.extend(
                f"{Path(stage_validator_report.get('path', '') or STAGE_VALIDATOR_REPORT_FILENAMES[normalized_current_stage]).name} {error}"
                for error in stage_validator_report.get("errors", [])
            )
            invalid.append("run_manifest_json")

    evidence_rows_scope_id = str(
        run_manifest_validation.get("artifact_scope_id", "")
        or dataset_manifest_validation.get("artifact_scope_id", "")
        or _infer_artifact_scope_id_from_paths(
            artifacts.get("metrics_json", ""),
            artifacts.get("dataset_manifest_json", ""),
            artifacts.get("run_manifest_json", ""),
            artifacts.get("report_md", ""),
        )
        or ""
    ).strip()
    evidence_rows_path = build_stage_evidence_rows_path(
        normalized_current_stage,
        artifact_scope_id=evidence_rows_scope_id,
    )
    evidence_rows_info = _load_json_artifact(
        str(
            _resolve_host_artifact_path(evidence_rows_path) or evidence_rows_path or ""
        )
    )
    evidence_rows_validation = (
        validate_evidence_rows_payload(
            evidence_rows_info.get("payload", {}),
            current_stage=normalized_current_stage,
            validation_design_review=validation_design_review,
            runtime_fingerprint=runtime_fingerprint,
            review_facets=review_facets,
        )
        if evidence_rows_info.get("present", False) and evidence_rows_info.get("parsed", False)
        else {
            "ready": False,
            "errors": (
                []
                if not evidence_rows_info.get("present", False)
                else ["evidence_rows_json_unreadable_or_not_dict"]
            ),
            "required_row_types": list(
                STAGE_EVIDENCE_ROWS_REQUIRED_ROW_TYPES.get(
                    normalized_current_stage,
                    (),
                )
            ),
            "missing_row_types": list(
                STAGE_EVIDENCE_ROWS_REQUIRED_ROW_TYPES.get(
                    normalized_current_stage,
                    (),
                )
            )
            if evidence_rows_info.get("present", False)
            else [],
            "evidence_rows": [],
        }
    )
    if evidence_rows_info.get("present", False) and not evidence_rows_validation.get(
        "ready", False
    ):
        schema_errors.extend(
            f"evidence_rows.json {error}"
            for error in evidence_rows_validation.get("errors", [])
        )
        invalid.append("evidence_rows_json")

    invalid = list(dict.fromkeys(item for item in invalid if item))

    metrics_error = ""
    if not metrics_info.get("present"):
        metrics_error = "metrics artifact missing"
    elif not metrics_info.get("parsed"):
        metrics_error = "metrics artifact unreadable"
    elif not has_numeric_metrics:
        metrics_error = "metrics artifact has no numeric metrics"

    dataset_manifest_errors = [
        str(error)
        for error in dataset_manifest_validation.get("errors", [])
        if str(error).strip()
    ]
    dataset_manifest_error = ""
    if not dataset_manifest_info.get("present"):
        dataset_manifest_error = "dataset_manifest.json missing"
    elif not dataset_manifest_info.get("parsed"):
        dataset_manifest_error = "dataset_manifest.json unreadable"
    elif dataset_manifest_errors:
        dataset_manifest_error = ";".join(dataset_manifest_errors)

    run_manifest_errors = [
        str(error)
        for error in run_manifest_validation.get("errors", [])
        if str(error).strip()
    ]
    run_manifest_error = ""
    if not run_manifest_info.get("present"):
        run_manifest_error = "run_manifest.json missing"
    elif not run_manifest_info.get("parsed"):
        run_manifest_error = "run_manifest.json unreadable"
    elif run_manifest_errors:
        run_manifest_error = ";".join(run_manifest_errors)
    if stage_validator_report.get("errors"):
        validator_error = ";".join(
            str(error)
            for error in stage_validator_report.get("errors", [])
            if str(error).strip()
        )
        run_manifest_error = (
            f"{run_manifest_error};{validator_error}"
            if run_manifest_error
            else validator_error
        )

    report_error = ""
    if not report_present:
        report_error = "report.md missing"
    elif not report_nonempty:
        report_error = "report.md empty"

    evidence_rows_error = ""
    if evidence_rows_info.get("present", False) and not evidence_rows_info.get(
        "parsed", False
    ):
        evidence_rows_error = "evidence_rows.json unreadable"
    elif evidence_rows_info.get("present", False) and evidence_rows_validation.get(
        "errors", []
    ):
        evidence_rows_error = ";".join(
            str(error)
            for error in evidence_rows_validation.get("errors", [])
            if str(error).strip()
        )

    details = {
        "required_present": len(missing) == 0,
        "metrics_json": {
            "path": metrics_path,
            "present": metrics_info.get("present", False),
            "parsed": metrics_info.get("parsed", False),
            "ready": metrics_info.get("present", False)
            and metrics_info.get("parsed", False)
            and has_numeric_metrics,
            "has_numeric_metrics": has_numeric_metrics,
            "error": metrics_error,
        },
        "dataset_manifest_json": {
            "path": artifacts.get("dataset_manifest_json", ""),
            "present": dataset_manifest_info.get("present", False),
            "parsed": dataset_manifest_info.get("parsed", False),
            "has_data_source": has_data_source,
            "ready": dataset_manifest_validation.get("ready", False),
            "is_real_data": dataset_manifest_validation.get("is_real_data", False),
            "missing_fields": dataset_manifest_validation.get("missing_fields", []),
            "validation_errors": dataset_manifest_validation.get("errors", []),
            "error": dataset_manifest_error,
        },
        "run_manifest_json": {
            "path": artifacts.get("run_manifest_json", ""),
            "present": run_manifest_info.get("present", False),
            "parsed": run_manifest_info.get("parsed", False),
            "ready": run_manifest_validation.get("ready", False),
            "missing_fields": run_manifest_validation.get("missing_fields", []),
            "validation_errors": run_manifest_validation.get("errors", []),
            "stage_evidence_ready": run_manifest_validation.get(
                "stage_evidence_ready", False
            ),
            "stage_evidence_missing_fields": run_manifest_validation.get(
                "stage_evidence_missing_fields", []
            ),
            "stage_evidence": run_manifest_validation.get("stage_evidence", {}),
            "validation": (
                stage_validator_report
                if isinstance(stage_validator_report, dict) and stage_validator_report
                else run_manifest_validation.get("validation", {})
            ),
            "validation_ready": (
                stage_validator_report.get("ready", False)
                if isinstance(stage_validator_report, dict) and stage_validator_report
                else run_manifest_validation.get("validation_ready", False)
            ),
            "validation_missing_fields": run_manifest_validation.get(
                "validation_missing_fields",
                [],
            ),
            "stage2_validator_report": (
                stage_validator_report
                if normalized_current_stage == "stage2_real_dataset_validation"
                else {}
            ),
            "error": run_manifest_error,
        },
        "report_md": {
            "path": report_path,
            "present": report_present,
            "nonempty": report_nonempty,
            "ready": report_present and report_nonempty,
            "error": report_error,
        },
        "evidence_rows_json": {
            "path": evidence_rows_path,
            "present": evidence_rows_info.get("present", False),
            "parsed": evidence_rows_info.get("parsed", False),
            "ready": bool(evidence_rows_validation.get("ready", False))
            if evidence_rows_info.get("present", False)
            else False,
            "required_row_types": evidence_rows_validation.get("required_row_types", []),
            "missing_row_types": evidence_rows_validation.get("missing_row_types", []),
            "promotion_ready": bool(
                evidence_rows_validation.get("promotion_ready", False)
            ),
            "promotion_blockers": evidence_rows_validation.get(
                "promotion_blockers",
                [],
            ),
            "promoted_row_ids": evidence_rows_validation.get("promoted_row_ids", []),
            "rejected_row_ids": evidence_rows_validation.get("rejected_row_ids", []),
            "evidence_rows": evidence_rows_validation.get("evidence_rows", []),
            "validation_errors": evidence_rows_validation.get("errors", []),
            "error": evidence_rows_error,
        },
        "paths": {
            key: value
            for key, value in artifacts.items()
            if key.endswith("_json") or key.endswith("_md")
        },
    }
    return {
        "ok": len(schema_errors) == 0,
        "ready": len(missing) == 0 and len(invalid) == 0,
        "files_present": len(missing) == 0,
        "schema_valid": len(schema_errors) == 0,
        "metrics_nonempty": has_numeric_metrics,
        "missing": missing,
        "invalid": invalid,
        "schema_errors": schema_errors,
        "details": details,
    }


def _resolve_host_artifact_path(path_text: Any) -> Path | None:
    normalized = str(path_text or "").strip()
    if not normalized:
        return None

    direct_path = Path(normalized)
    if direct_path.exists():
        return direct_path

    normalized_posix = normalized.replace("\\", "/")
    project_root = Path.cwd()
    project_root_prefix = f"{PROJECT_ROOT_DIR}/"
    root_results_prefix = f"{ROOT_RESULTS_DIR}/"
    legacy_results_prefix = f"{LEGACY_RESULTS_DIR}/"

    if normalized_posix == PROJECT_ROOT_DIR:
        candidate = project_root
    elif normalized_posix.startswith(project_root_prefix):
        candidate = project_root / normalized_posix[len(project_root_prefix):]
    elif normalized_posix == ROOT_RESULTS_DIR or normalized_posix == LEGACY_RESULTS_DIR:
        candidate = project_root / "results"
    elif normalized_posix.startswith(root_results_prefix):
        candidate = project_root / "results" / normalized_posix[len(root_results_prefix):]
    elif normalized_posix.startswith(legacy_results_prefix):
        candidate = project_root / "results" / normalized_posix[len(legacy_results_prefix):]
    else:
        return None

    return candidate


def _validate_stage2_selected_candidate_alignment(
    payload: Any,
    *,
    data_source: dict[str, Any],
    stage_artifact_dir: str,
    artifact_scope_id: str,
) -> dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    data_source = data_source if isinstance(data_source, dict) else {}
    selection_helper = (
        payload.get("selection_helper", {})
        if isinstance(payload.get("selection_helper", {}), dict)
        else {}
    )
    plan_output_path = str(selection_helper.get("plan_output_path", "") or "").strip()
    if not plan_output_path:
        normalized_stage_dir = str(stage_artifact_dir or "").rstrip("/")
        if normalized_stage_dir:
            plan_output_path = f"{normalized_stage_dir}/dataset_selection_plan.json"
        else:
            plan_output_path = (
                f"{build_stage_artifact_dir('stage2_real_dataset_validation', artifact_scope_id=artifact_scope_id)}/"
                "dataset_selection_plan.json"
            )

    errors: list[str] = []
    host_plan_path = _resolve_host_artifact_path(plan_output_path)
    if host_plan_path is None or not host_plan_path.exists():
        return {
            "ready": False,
            "errors": [
                "stage2_real_dataset_validation_dataset_selection_plan_missing"
            ],
            "plan_output_path": plan_output_path,
            "selected_candidate": {},
        }

    try:
        plan_payload = json.loads(host_plan_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "ready": False,
            "errors": [
                f"stage2_real_dataset_validation_dataset_selection_plan_unreadable:{exc}"
            ],
            "plan_output_path": plan_output_path,
            "selected_candidate": {},
        }

    if not isinstance(plan_payload, dict):
        return {
            "ready": False,
            "errors": [
                "stage2_real_dataset_validation_dataset_selection_plan_not_dict"
            ],
            "plan_output_path": plan_output_path,
            "selected_candidate": {},
        }

    selected_candidate = (
        plan_payload.get("selected_candidate", {})
        if isinstance(plan_payload.get("selected_candidate", {}), dict)
        else {}
    )
    if not selected_candidate:
        return {
            "ready": False,
            "errors": [
                "stage2_real_dataset_validation_selected_candidate_missing_from_plan"
            ],
            "plan_output_path": plan_output_path,
            "selected_candidate": {},
        }

    observed_source = str(data_source.get("source", "") or "").strip().lower()
    observed_name = str(data_source.get("dataset_name", "") or "").strip()
    observed_id = str(data_source.get("dataset_id", "") or "").strip()
    candidate_source = str(selected_candidate.get("source", "") or "").strip().lower()
    candidate_name = str(selected_candidate.get("dataset_name", "") or "").strip()
    candidate_id = str(selected_candidate.get("dataset_id", "") or "").strip()

    if candidate_source and observed_source != candidate_source:
        errors.append(
            "stage2_real_dataset_validation_selected_candidate_source_mismatch:"
            f"{observed_source or 'missing'}->{candidate_source}"
        )
    if candidate_name and observed_name != candidate_name:
        errors.append(
            "stage2_real_dataset_validation_selected_candidate_dataset_name_mismatch:"
            f"{observed_name or 'missing'}->{candidate_name}"
        )
    if candidate_id and observed_id != candidate_id:
        errors.append(
            "stage2_real_dataset_validation_selected_candidate_dataset_id_mismatch:"
            f"{observed_id or 'missing'}->{candidate_id}"
        )

    return {
        "ready": len(errors) == 0,
        "errors": errors,
        "plan_output_path": plan_output_path,
        "selected_candidate": selected_candidate,
    }


def _validate_stage_validator_report(
    validation: Any,
    *,
    stage_name: Any,
    metrics_payload: dict[str, Any],
    freshness_reference_paths: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(stage_name, "")
    base = {
        "stage_name": normalized_stage,
        "validator_script": "",
        "validator_script_host_path": "",
        "validator_script_present": False,
        "path": "",
        "host_path": "",
        "present": False,
        "parsed": False,
        "ready": False,
        "status": "",
        "report_status": "",
        "ok": False,
        "missing": [],
        "invalid": [],
        "schema_errors": [],
        "errors": [],
        "metrics_checked": [],
        "validator_status": "",
        "validator_exit_code": None,
    }

    if not isinstance(validation, dict):
        return {
            **base,
            "errors": [
                f"{normalized_stage}_validation_not_dict"
            ],
        }

    validator_script = str(validation.get("validator_script", "") or "").strip()
    validator_status = str(validation.get("validator_status", "") or "").strip().lower()
    validator_exit_code = validation.get("validator_exit_code", None)
    artifact_scope_id = _infer_artifact_scope_id_from_paths(
        validator_script,
        str(validation.get("validation_report_path", "") or ""),
        *(freshness_reference_paths or ()),
    )
    base["validator_script"] = validator_script
    base["validator_status"] = validator_status
    base["validator_exit_code"] = validator_exit_code

    if not validator_script:
        base["errors"] = ["validator_script_missing"]
        return base

    host_validator_script = _resolve_host_artifact_path(validator_script)
    if host_validator_script is None:
        base["errors"] = ["validator_script_unresolvable_on_host"]
        return base
    expected_validator_script = build_stage_validator_script_path(
        normalized_stage,
        artifact_scope_id=artifact_scope_id,
    )
    if artifact_scope_id and validator_script != expected_validator_script:
        base["errors"] = ["validator_script_path_mismatch"]
        return base
    base["validator_script_host_path"] = str(host_validator_script)
    if not host_validator_script.exists():
        base["errors"] = ["validator_script_file_missing"]
        return base
    base["validator_script_present"] = True

    report_path = str(validation.get("validation_report_path", "") or "").strip()
    base["path"] = report_path
    if not report_path:
        return {
            **base,
            "errors": [
                "validation_report_path_missing"
            ],
        }

    host_report_path = _resolve_host_artifact_path(report_path)
    if host_report_path is None:
        return {
            **base,
            "errors": [
                "validation_report_path_unresolvable_on_host"
            ],
        }
    expected_report_path = build_stage_validation_report_path(
        normalized_stage,
        artifact_scope_id=artifact_scope_id,
    )
    if artifact_scope_id and report_path != expected_report_path:
        return {
            **base,
            "errors": [
                "validation_report_path_mismatch"
            ],
        }

    base["host_path"] = str(host_report_path)
    if not host_report_path.exists():
        return {
            **base,
            "errors": [
                "validation_report_file_missing"
            ],
        }

    base["present"] = True
    try:
        report_payload = json.loads(host_report_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            **base,
            "errors": [
                f"validation_report_unreadable:{exc}"
            ],
        }

    base["parsed"] = True
    status = str(report_payload.get("status", "") or "").strip().lower()
    report_ok = report_payload.get("ok")
    report_missing = (
        report_payload.get("missing", [])
        if isinstance(report_payload.get("missing", []), list)
        else []
    )
    report_invalid = (
        report_payload.get("invalid", [])
        if isinstance(report_payload.get("invalid", []), list)
        else []
    )
    report_schema_errors = (
        report_payload.get("schema_errors", [])
        if isinstance(report_payload.get("schema_errors", []), list)
        else []
    )
    report_explicit_errors = report_payload.get("errors", [])
    report_error = str(report_payload.get("error", "") or "").strip()
    errors: list[str] = []
    status_passed = status == "passed" or (
        not status
        and bool(report_ok)
        and not report_missing
        and not report_invalid
        and not report_schema_errors
        and not report_error
    )
    base["status"] = validator_status
    base["report_status"] = "passed" if status_passed else status
    base["ok"] = bool(report_ok)
    base["missing"] = [str(item) for item in report_missing if str(item).strip()]
    base["invalid"] = [str(item) for item in report_invalid if str(item).strip()]
    base["schema_errors"] = [
        str(item) for item in report_schema_errors if str(item).strip()
    ]
    report_stage_name = str(report_payload.get("stage_name", "") or "").strip()
    if report_stage_name and normalized_stage and report_stage_name != normalized_stage:
        errors.append(
            f"validation_report_stage_name_mismatch:{report_stage_name}->{normalized_stage}"
        )
    if not status_passed:
        errors.append("validation_report_status_not_passed")
    if report_missing or report_invalid or report_schema_errors or report_error:
        errors.append("validation_report_contains_errors")
    if isinstance(report_explicit_errors, list) and any(
        str(item).strip() for item in report_explicit_errors
    ):
        errors.append("validation_report_contains_errors")

    try:
        manifest_exit_code = int(
            validator_exit_code if validator_exit_code is not None else 1
        )
    except Exception:
        manifest_exit_code = 1

    if validator_status != "passed":
        errors.append("validator_manifest_status_not_passed")
    if manifest_exit_code != 0:
        errors.append("validator_manifest_exit_code_not_zero")

    metrics_verified = (
        report_payload.get("metrics_verified", {})
        if isinstance(report_payload.get("metrics_verified", {}), dict)
        else {}
    )
    comparable_metrics: list[str] = []
    if metrics_verified:
        for key, value in metrics_payload.items():
            if (
                key in metrics_verified
                and isinstance(value, (int, float))
                and not isinstance(value, bool)
                and isinstance(metrics_verified.get(key), (int, float))
                and not isinstance(metrics_verified.get(key), bool)
            ):
                comparable_metrics.append(str(key))

    base["metrics_checked"] = comparable_metrics
    if metrics_verified and not comparable_metrics:
        errors.append("validation_report_metrics_not_aligned_with_current_metrics")
    for key in comparable_metrics:
        current_value = float(metrics_payload.get(key))
        report_value = float(metrics_verified.get(key))
        if abs(current_value - report_value) > 1e-3:
            errors.append(
                "validation_report_metric_mismatch:"
                f"{key}:{report_value}->{current_value}"
            )

    if comparable_metrics:
        for key in comparable_metrics:
            if key not in base["metrics_checked"]:
                base["metrics_checked"].append(key)

    freshness_reference_mtimes = []
    for reference_path in freshness_reference_paths or []:
        host_reference = _resolve_host_artifact_path(reference_path)
        if host_reference is None or not host_reference.exists():
            continue
        try:
            freshness_reference_mtimes.append(host_reference.stat().st_mtime)
        except Exception:
            continue

    try:
        report_mtime = host_report_path.stat().st_mtime
    except Exception:
        report_mtime = 0.0
    if freshness_reference_mtimes:
        newest_reference_mtime = max(freshness_reference_mtimes)
        if report_mtime + 1.0 < newest_reference_mtime:
            errors.append("validation_report_stale_against_current_stage_artifacts")

    base["ready"] = len(errors) == 0
    base["errors"] = errors
    return base


def build_empty_artifact_probe(
    *,
    required_artifacts: tuple[str, ...] | list[str] | None = None,
) -> dict[str, Any]:
    normalized_required = [
        str(item).strip()
        for item in (required_artifacts or ())
        if str(item).strip()
    ]
    return {
        "ready": False,
        "missing": normalized_required,
        "invalid": [],
        "details": {},
    }


def _artifact_probe_indicates_stale_root_carryover(
    probe: dict[str, Any] | None,
    *,
    current_stage: str,
) -> bool:
    normalized_stage = resolve_stage_name(current_stage, "")
    if normalized_stage in {"", "stage1_basic_validation", "completed"}:
        return False

    normalized_probe = probe if isinstance(probe, dict) else {}
    if not bool(normalized_probe.get("present", False)):
        return False

    error_parts = [str(normalized_probe.get("error", "") or "").strip()]
    validation_errors = (
        normalized_probe.get("validation_errors", [])
        if isinstance(normalized_probe.get("validation_errors", []), list)
        else []
    )
    error_parts.extend(
        str(item).strip() for item in validation_errors if str(item).strip()
    )
    error_blob = ";".join(part for part in error_parts if part).lower()
    if not error_blob:
        return False

    if "stage_name_mismatch:" in error_blob and f"->{normalized_stage}" in error_blob:
        return True

    if normalized_stage == "stage2_real_dataset_validation":
        if any(
            marker in error_blob
            for marker in (
                "stage2_real_dataset_validation_requires_real_data",
                "stage2_real_dataset_validation_rejects_synthetic_data",
                "stage2_real_dataset_validation_rejects_synt",
            )
        ):
            return True
        if (
            "code_entrypoint_outside_stage_generated_dir:" in error_blob
            and "/stage1/generated/" in error_blob.replace("\\", "/")
        ):
            return True

    return False


def _should_defer_root_report_candidate(
    path_text: Any,
    *,
    current_stage: str,
    candidate_paths: list[str] | None,
) -> bool:
    normalized_stage = resolve_stage_name(current_stage, "")
    if normalized_stage in {"", "stage1_basic_validation", "completed"}:
        return False

    normalized_path = str(path_text or "").strip().replace("\\", "/")
    if not normalized_path:
        return False

    artifact_scope_id = try_extract_artifact_scope_id(normalized_path)
    canonical_report_path = build_canonical_artifact_paths(
        include_optional=False,
        artifact_scope_id=artifact_scope_id,
    )["report_md"].replace("\\", "/")
    if normalized_path != canonical_report_path:
        return False

    current_stage_report_path = (
        f"{build_stage_artifact_dir(normalized_stage, artifact_scope_id=artifact_scope_id)}/report.md"
    ).replace("\\", "/")
    normalized_candidates = [
        str(item or "").strip().replace("\\", "/")
        for item in (candidate_paths if isinstance(candidate_paths, list) else [])
        if str(item or "").strip()
    ]
    return current_stage_report_path in normalized_candidates


def probe_required_artifacts(
    read_artifact_text: Callable[[str], str],
    *,
    candidate_map: dict[str, list[str]],
    required_artifacts: tuple[str, ...] | list[str],
    current_stage: str = "stage1_basic_validation",
) -> dict[str, Any]:
    normalized_required = [
        str(item).strip() for item in required_artifacts if str(item).strip()
    ]
    if not callable(read_artifact_text):
        return build_empty_artifact_probe(required_artifacts=normalized_required)

    details: dict[str, Any] = {}
    missing: list[str] = []
    invalid: list[str] = []
    normalized_candidate_map = candidate_map if isinstance(candidate_map, dict) else {}

    for artifact_name in normalized_required:
        probe = read_first_available_artifact(
            read_artifact_text,
            normalized_candidate_map.get(artifact_name, []),
            artifact_name=artifact_name,
            current_stage=current_stage,
        )
        details[artifact_name] = probe
        if not probe.get("present", False):
            missing.append(artifact_name)
        elif not probe.get("ready", False):
            invalid.append(artifact_name)

    return {
        "ready": len(missing) == 0 and len(invalid) == 0,
        "missing": missing,
        "invalid": invalid,
        "details": details,
    }


def read_first_available_artifact(
    read_artifact_text: Callable[[str], str],
    candidate_paths: list[str],
    *,
    artifact_name: str,
    current_stage: str = "stage1_basic_validation",
) -> dict[str, Any]:
    if not callable(read_artifact_text):
        return {
            "path": "",
            "present": False,
            "ready": False,
            "parsed": False,
            "error": "artifact_reader_not_callable",
        }

    first_present_probe: dict[str, Any] | None = None
    for path in candidate_paths if isinstance(candidate_paths, list) else []:
        try:
            content = read_artifact_text(path)
        except Exception:
            continue
        if not isinstance(content, str) or not content.strip():
            continue

        probe = validate_artifact_content(
            artifact_name,
            content,
            current_stage=current_stage,
        )
        probe["path"] = str(path)
        if not probe.get("present", False):
            continue
        if artifact_name == "report_md" and _should_defer_root_report_candidate(
            path,
            current_stage=current_stage,
            candidate_paths=candidate_paths,
        ):
            if first_present_probe is None:
                first_present_probe = probe
            continue
        if not _artifact_probe_indicates_stale_root_carryover(
            probe,
            current_stage=current_stage,
        ):
            return probe
        if first_present_probe is None:
            first_present_probe = probe

    if first_present_probe is not None:
        return first_present_probe

    return {
        "path": "",
        "present": False,
        "ready": False,
        "parsed": False,
        "error": "artifact_not_found",
    }


def validate_artifact_content(
    artifact_name: str,
    content: str,
    *,
    current_stage: str = "stage1_basic_validation",
) -> dict[str, Any]:
    base = {
        "present": True,
        "ready": False,
        "parsed": False,
        "error": "",
    }

    if artifact_name == "report_md":
        base["parsed"] = True
        base["ready"] = bool(str(content or "").strip())
        if not base["ready"]:
            base["error"] = "empty_report"
        return base

    try:
        payload = json.loads(content)
    except Exception as exc:
        base["error"] = str(exc)
        return base

    base["parsed"] = isinstance(payload, dict)
    if not isinstance(payload, dict):
        base["error"] = "artifact_payload_not_dict"
        return base

    if artifact_name == "metrics_json":
        metrics = payload.get("metrics") if isinstance(payload.get("metrics"), dict) else payload
        has_numeric_metrics = any(
            _metric_value_is_numeric(value)
            for value in metrics.values()
        ) if isinstance(metrics, dict) else False
        base["has_numeric_metrics"] = has_numeric_metrics
        base["ready"] = has_numeric_metrics
        if not has_numeric_metrics:
            base["error"] = "no_numeric_metrics"
        return base

    if artifact_name == "dataset_manifest_json":
        validation = validate_dataset_manifest_payload(
            payload,
            current_stage=current_stage,
        )
        data_source = validation.get("data_source", {})
        base["source"] = str(data_source.get("source", "") or "").strip()
        base["data_source"] = data_source if isinstance(data_source, dict) else {}
        base["dataset_name"] = str(
            validation.get("data_source_dataset_name", "") or ""
        ).strip()
        base["has_data_source_provenance"] = bool(
            validation.get("has_data_source_provenance", False)
        )
        base["is_synthetic"] = data_source.get("is_synthetic")
        base["is_real_data"] = bool(validation.get("is_real_data", False))
        base["missing_fields"] = validation.get("missing_fields", [])
        base["validation_errors"] = validation.get("errors", [])
        base["ready"] = bool(validation.get("ready", False))
        if not base["ready"]:
            base["error"] = ";".join(validation.get("errors", [])) or "dataset_manifest_semantics_invalid"
        return base

    if artifact_name == "evidence_rows_json":
        validation = validate_evidence_rows_payload(
            payload,
            current_stage=current_stage,
        )
        base["stage_name"] = validation.get("stage_name", "")
        base["required_row_types"] = validation.get("required_row_types", [])
        base["missing_row_types"] = validation.get("missing_row_types", [])
        base["evidence_rows"] = validation.get("evidence_rows", [])
        base["validation_errors"] = validation.get("errors", [])
        base["ready"] = bool(validation.get("ready", False))
        if not base["ready"]:
            base["error"] = ";".join(validation.get("errors", [])) or "evidence_rows_semantics_invalid"
        return base

    if artifact_name == "run_manifest_json":
        validation = validate_run_manifest_payload(
            payload,
            current_stage=current_stage,
        )
        base["stage_name"] = validation.get("stage_name", "")
        base["final_status"] = validation.get("final_status", "")
        base["stage_evidence_ready"] = validation.get("stage_evidence_ready", False)
        base["stage_evidence_missing_fields"] = validation.get(
            "stage_evidence_missing_fields", []
        )
        base["stage_evidence"] = validation.get("stage_evidence", {})
        base["validation"] = validation.get("validation", {})
        base["validation_ready"] = validation.get("validation_ready", False)
        base["validation_missing_fields"] = validation.get(
            "validation_missing_fields",
            [],
        )
        base["missing_fields"] = validation.get("missing_fields", [])
        base["validation_errors"] = validation.get("errors", [])
        base["ready"] = bool(validation.get("ready", False))
        if not base["ready"]:
            base["error"] = ";".join(validation.get("errors", [])) or "run_manifest_semantics_invalid"
        return base

    base["ready"] = bool(payload)
    if not base["ready"]:
        base["error"] = "empty_artifact"
    return base


def summarize_artifact_probe(
    artifact_probe: Any,
    *,
    include_parsed: bool = False,
    error_limit: int | None = 200,
) -> dict[str, Any]:
    probe = artifact_probe if isinstance(artifact_probe, dict) else {}
    details = probe.get("details", {}) if isinstance(probe.get("details", {}), dict) else {}
    detail_summary: dict[str, Any] = {}

    for key, value in details.items():
        if not isinstance(value, dict):
            continue
        item_summary: dict[str, Any] = {
            "present": bool(value.get("present", False)),
            "ready": bool(value.get("ready", False)),
            "error": str(value.get("error", "") or ""),
        }
        if isinstance(error_limit, int) and error_limit >= 0:
            item_summary["error"] = item_summary["error"][:error_limit]
        if include_parsed or "parsed" in value:
            item_summary["parsed"] = bool(value.get("parsed", False))
        if "has_numeric_metrics" in value:
            item_summary["has_numeric_metrics"] = bool(
                value.get("has_numeric_metrics", False)
            )
        if "is_real_data" in value:
            item_summary["is_real_data"] = bool(value.get("is_real_data", False))
        if "source" in value:
            item_summary["source"] = str(value.get("source", "") or "")
        if "stage_evidence_ready" in value:
            item_summary["stage_evidence_ready"] = bool(
                value.get("stage_evidence_ready", False)
            )
        detail_summary[str(key)] = item_summary

    return {
        "ready": bool(probe.get("ready", False)),
        "missing": [
            str(item) for item in probe.get("missing", []) if str(item).strip()
        ]
        if isinstance(probe.get("missing", []), list)
        else [],
        "invalid": [
            str(item) for item in probe.get("invalid", []) if str(item).strip()
        ]
        if isinstance(probe.get("invalid", []), list)
        else [],
        "details": detail_summary,
    }


def artifact_probe_has_structured_activity(
    artifact_probe: Any,
    *,
    required_artifacts: tuple[str, ...] | list[str] | None = None,
) -> bool:
    summary = summarize_artifact_probe(artifact_probe, include_parsed=True)
    details = summary.get("details", {})
    if not isinstance(details, dict):
        return False

    target_artifacts = [
        str(item).strip()
        for item in (required_artifacts or details.keys())
        if str(item).strip()
    ]
    for artifact_name in target_artifacts:
        info = details.get(artifact_name, {})
        if not isinstance(info, dict):
            continue
        if bool(
            info.get("present", False)
            or info.get("parsed", False)
            or info.get("ready", False)
        ):
            return True
    return False


def artifact_probe_has_recovery_signal(artifact_probe: Any) -> bool:
    summary = summarize_artifact_probe(artifact_probe, include_parsed=True)
    if summary.get("ready", False):
        return True

    details = summary.get("details", {})
    if not isinstance(details, dict):
        return False

    metrics_probe = (
        details.get("metrics_json", {})
        if isinstance(details.get("metrics_json", {}), dict)
        else {}
    )
    run_manifest_probe = (
        details.get("run_manifest_json", {})
        if isinstance(details.get("run_manifest_json", {}), dict)
        else {}
    )
    report_probe = (
        details.get("report_md", {})
        if isinstance(details.get("report_md", {}), dict)
        else {}
    )

    has_metrics = bool(
        metrics_probe.get("ready", False)
        or metrics_probe.get("has_numeric_metrics", False)
    )
    has_run_manifest = bool(run_manifest_probe.get("ready", False))
    has_report = bool(report_probe.get("ready", False))
    return has_run_manifest and (has_metrics or has_report)


def _validate_canonical_artifact_paths(
    payload: Any,
    *,
    required_keys: tuple[str, ...],
    artifact_scope_id: str = "",
    strict_paths: bool = False,
) -> dict[str, Any]:
    normalized_payload = _normalize_canonical_artifact_paths(
        payload,
        required_keys=required_keys,
        artifact_scope_id=artifact_scope_id,
        strict_paths=strict_paths,
    )
    resolved_scope = artifact_scope_id or _infer_artifact_scope_id_from_paths(
        *[
            str(normalized_payload.get(key, "") or "").strip()
            for key in required_keys
        ]
    )
    expected_paths = build_canonical_artifact_paths(
        include_optional=True,
        artifact_scope_id=resolved_scope,
    )
    errors: list[str] = []
    if not normalized_payload:
        return {
            "errors": ["canonical_artifact_paths_missing_or_not_dict"],
        }

    for key in required_keys:
        value = str(normalized_payload.get(key, "") or "").strip()
        if not value:
            errors.append(f"canonical_artifact_paths_missing:{key}")
            continue
        expected_value = expected_paths.get(key, "")
        if expected_value and value != expected_value:
            errors.append(f"canonical_artifact_paths_mismatch:{key}")

    return {
        "errors": errors,
    }


_LEGACY_CANONICAL_ARTIFACT_KEY_ALIASES = {
    "metrics_json": ("metrics",),
    "dataset_manifest_json": ("dataset_manifest",),
    "run_manifest_json": ("run_manifest",),
    "report_md": ("report",),
}


def _normalize_canonical_artifact_paths(
    payload: Any,
    *,
    required_keys: tuple[str, ...],
    artifact_scope_id: str = "",
    strict_paths: bool = False,
) -> dict[str, str]:
    if not isinstance(payload, dict):
        return {}

    normalized: dict[str, str] = {}
    raw_values: dict[str, str] = {}

    for key in required_keys:
        raw_value = str(payload.get(key, "") or "").strip()
        if not raw_value:
            for alias in _LEGACY_CANONICAL_ARTIFACT_KEY_ALIASES.get(key, ()):
                alias_value = str(payload.get(alias, "") or "").strip()
                if alias_value:
                    raw_value = alias_value
                    break
        if not raw_value:
            continue
        raw_values[key] = raw_value

    resolved_scope = artifact_scope_id or _infer_artifact_scope_id_from_paths(
        *raw_values.values()
    )
    expected_paths = build_canonical_artifact_paths(
        include_optional=True,
        artifact_scope_id=resolved_scope,
    )
    for key, raw_value in raw_values.items():
        normalized[key] = _coerce_canonical_artifact_path_value(
            raw_value,
            expected_paths.get(key, ""),
            strict_paths=strict_paths,
        )

    for key, raw_value in payload.items():
        if key in normalized or key in required_keys:
            continue
        if key in _LEGACY_CANONICAL_ARTIFACT_KEY_ALIASES:
            continue
        value = str(raw_value or "").strip()
        if value:
            normalized[str(key)] = value
    return normalized


def _coerce_canonical_artifact_path_value(
    value: str,
    expected_value: str,
    *,
    strict_paths: bool = False,
) -> str:
    raw_value = str(value or "").strip().replace("\\", "/")
    expected = str(expected_value or "").strip().replace("\\", "/")
    if not raw_value or not expected:
        return raw_value
    if raw_value == expected:
        return expected
    if strict_paths:
        return raw_value

    raw_name = Path(raw_value).name
    expected_name = Path(expected).name
    if raw_name and expected_name and raw_name == expected_name:
        return expected
    return raw_value


def _normalize_stage_evidence_payload(
    payload: Any,
    *,
    stage_name: str,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}

    raw_stage_evidence = payload.get("stage_evidence")
    stage_evidence = raw_stage_evidence if isinstance(raw_stage_evidence, dict) else {}
    normalized = dict(stage_evidence)

    nested_stage_evidence = stage_evidence.get(stage_name)
    if isinstance(nested_stage_evidence, dict):
        for key, value in nested_stage_evidence.items():
            normalized.setdefault(str(key), value)

    return normalized


def _normalize_stage_evidence_value(
    value: Any,
    *,
    field_name: str,
    stage_name: str,
    payload: Any,
) -> Any:
    if field_name == "stage2_artifact_validation":
        return _normalize_stage2_artifact_validation_value(
            value,
            stage_name=stage_name,
        )
    if field_name == "hypothesis_faithful_validation":
        return _normalize_stage2_hypothesis_faithful_validation_value(
            value,
            payload=payload,
        )
    if field_name == "baseline_comparison" and stage_name == "stage3_systematic_tuning":
        return _normalize_stage3_baseline_comparison_value(
            value,
            payload=payload,
        )
    if (
        field_name == "multi_dataset_validation"
        and stage_name == "stage4_research_exploration"
    ):
        return _normalize_stage4_multi_dataset_validation_value(value)
    return value


def _normalize_stage2_artifact_validation_value(
    value: Any,
    *,
    stage_name: str,
) -> Any:
    if not isinstance(value, dict) or not value:
        return value

    normalized = dict(value)
    if "report_path" in normalized and "validation_report_path" not in normalized:
        normalized["validation_report_path"] = normalized.get("report_path")
    if "script_path" in normalized and "validator_script" not in normalized:
        normalized["validator_script"] = normalized.get("script_path")
    if "status" in normalized and "validator_status" not in normalized:
        normalized["validator_status"] = normalized.get("status")
    if "exit_code" in normalized and "validator_exit_code" not in normalized:
        normalized["validator_exit_code"] = normalized.get("exit_code")
    return normalized


def _normalize_stage2_hypothesis_faithful_validation_value(
    value: Any,
    *,
    payload: Any,
) -> Any:
    if not isinstance(value, dict) or not value:
        return value

    normalized = dict(value)

    alias_map = {
        "core_hypothesis_components_executed": "core_hypothesis_components",
        "executed_core_components": "executed_components",
        "critical_components_still_missing": "missing_critical_components",
        "components_not_executed": "missing_critical_components",
        "proxy_or_placeholder_components_used": "proxy_or_placeholder_components",
        "faithfulness_assessment": "summary",
    }
    for legacy_key, canonical_key in alias_map.items():
        if canonical_key not in normalized and legacy_key in normalized:
            normalized[canonical_key] = normalized.get(legacy_key)

    if "executed_components" not in normalized and "core_hypothesis_components" in normalized:
        normalized["executed_components"] = normalized.get(
            "core_hypothesis_components"
        )

    evidence = (
        normalized.get("evidence", {})
        if isinstance(normalized.get("evidence", {}), dict)
        else {}
    )
    evidence = dict(evidence)
    if "entrypoints" not in evidence:
        code_entrypoints = (
            payload.get("code_entrypoints", [])
            if isinstance(payload, dict)
            and isinstance(payload.get("code_entrypoints", []), list)
            else []
        )
        evidence["entrypoints"] = _normalize_code_entrypoint_paths(code_entrypoints)
    if "metrics" not in evidence:
        numeric_metrics = normalized.get("numeric_metrics")
        if isinstance(numeric_metrics, (dict, list)):
            evidence["metrics"] = numeric_metrics
        else:
            artifact_links = (
                normalized.get("artifact_links", {})
                if isinstance(normalized.get("artifact_links", {}), dict)
                else {}
            )
            if artifact_links:
                evidence["metrics"] = artifact_links
    normalized["evidence"] = evidence

    missing_components = (
        normalized.get("missing_critical_components", [])
        if isinstance(normalized.get("missing_critical_components", []), list)
        else []
    )
    proxy_components = (
        normalized.get("proxy_or_placeholder_components", [])
        if isinstance(normalized.get("proxy_or_placeholder_components", []), list)
        else []
    )
    raw_status = str(normalized.get("status", "") or "").strip().lower()
    summary = str(normalized.get("summary", "") or "").strip().lower()
    failure_markers = bool(
        missing_components
        or proxy_components
        or any(
            marker in summary
            for marker in ("not yet", "not a faithful", "proxy", "toy", "placeholder")
        )
    )
    if raw_status in {"failed", "partial", "blocked", "not_passed"}:
        normalized["status"] = "failed_method_faithfulness"
    elif raw_status not in {"passed", "failed_method_faithfulness"} and failure_markers:
        normalized["status"] = "failed_method_faithfulness"

    if str(normalized.get("status", "") or "").strip().lower() == "failed_method_faithfulness":
        core_components = [
            str(item).strip()
            for item in (
                normalized.get("core_hypothesis_components", [])
                if isinstance(normalized.get("core_hypothesis_components", []), list)
                else []
            )
            if str(item).strip()
        ]
        executed_components = [
            str(item).strip()
            for item in (
                normalized.get("executed_components", [])
                if isinstance(normalized.get("executed_components", []), list)
                else []
            )
            if str(item).strip()
        ]
        missing_components = [
            str(item).strip()
            for item in (
                normalized.get("missing_critical_components", [])
                if isinstance(normalized.get("missing_critical_components", []), list)
                else []
            )
            if str(item).strip()
        ]
        executed_component_set = set(executed_components)
        normalized["core_hypothesis_components"] = [
            item for item in core_components if item in executed_component_set
        ]
        for item in core_components:
            if item in executed_component_set or item in missing_components:
                continue
            missing_components.append(item)
        normalized["missing_critical_components"] = missing_components

    return normalized


def _normalize_stage3_baseline_comparison_value(
    value: Any,
    *,
    payload: Any,
) -> Any:
    if not isinstance(value, dict) or not value:
        return value

    normalized = dict(value)
    candidate = (
        normalized.get("candidate", {})
        if isinstance(normalized.get("candidate", {}), dict)
        else {}
    )
    baseline = (
        normalized.get("baseline", {})
        if isinstance(normalized.get("baseline", {}), dict)
        else {}
    )
    artifact_scope_id = _infer_artifact_scope_id_from_manifest_payload(payload)

    def _normalize_origin(raw_value: Any) -> str:
        origin = str(raw_value or "").strip().lower()
        if origin in {"measured_real_experiment", "literature_reference"}:
            return origin
        if any(
            marker in origin
            for marker in ("literature", "reference", "citation", "url")
        ):
            return "literature_reference"
        if any(
            marker in origin
            for marker in ("measured", "real_data", "real-data", "execution", "stage2", "stage3")
        ):
            return "measured_real_experiment"
        return origin

    if "candidate_origin" not in normalized and candidate:
        normalized["candidate_origin"] = _normalize_origin(
            candidate.get("origin", candidate.get("source", ""))
        )
    if "baseline_origin" not in normalized and baseline:
        normalized["baseline_origin"] = _normalize_origin(
            baseline.get("origin", baseline.get("source", ""))
        )

    if "metric" not in normalized:
        metric_name = str(
            normalized.get(
                "metric_name",
                normalized.get("primary_metric_name", ""),
            )
            or ""
        ).strip()
        if metric_name:
            normalized["metric"] = metric_name

    if "candidate_score" not in normalized and isinstance(
        candidate.get("value"), (int, float)
    ):
        normalized["candidate_score"] = float(candidate["value"])
    if "baseline_score" not in normalized and isinstance(
        baseline.get("value"), (int, float)
    ):
        normalized["baseline_score"] = float(baseline["value"])

    candidate_origin = str(normalized.get("candidate_origin", "") or "").strip().lower()
    baseline_origin = str(normalized.get("baseline_origin", "") or "").strip().lower()
    if candidate_origin == "measured_real_experiment" and not str(
        normalized.get("candidate_run_ref", "") or ""
    ).strip():
        normalized["candidate_run_ref"] = (
            f"{build_stage_artifact_dir('stage3_systematic_tuning', artifact_scope_id=artifact_scope_id)}/run_manifest.json"
        )
    if candidate_origin == "literature_reference":
        candidate_url = str(candidate.get("url", candidate.get("artifact_path", "")) or "").strip()
        candidate_citation = str(candidate.get("citation", "") or "").strip()
        if candidate_url and "candidate_url" not in normalized:
            normalized["candidate_url"] = candidate_url
        if candidate_citation and "candidate_citation" not in normalized:
            normalized["candidate_citation"] = candidate_citation

    if baseline_origin == "measured_real_experiment" and not str(
        normalized.get("baseline_run_ref", "") or ""
    ).strip():
        normalized["baseline_run_ref"] = (
            f"{build_stage_artifact_dir('stage2_real_dataset_validation', artifact_scope_id=artifact_scope_id)}/run_manifest.json"
        )
    if baseline_origin == "literature_reference":
        baseline_url = str(baseline.get("url", baseline.get("artifact_path", "")) or "").strip()
        baseline_citation = str(baseline.get("citation", "") or "").strip()
        if baseline_url and "baseline_url" not in normalized:
            normalized["baseline_url"] = baseline_url
        if baseline_citation and "baseline_citation" not in normalized:
            normalized["baseline_citation"] = baseline_citation

    return normalized


def _normalize_stage4_multi_dataset_validation_value(value: Any) -> Any:
    if isinstance(value, list):
        rows = value
    elif isinstance(value, dict):
        rows = (
            value.get("rows", value.get("datasets", value.get("items", [])))
            if isinstance(
                value.get("rows", value.get("datasets", value.get("items", []))),
                list,
            )
            else []
        )
    else:
        return value

    normalized_rows: list[dict[str, Any]] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        normalized_item = dict(item)
        if not any(
            str(normalized_item.get(key, "") or "").strip()
            for key in ("dataset", "dataset_name", "source")
        ):
            dataset_identity = str(normalized_item.get("dataset_id", "") or "").strip()
            if dataset_identity:
                normalized_item["dataset_name"] = dataset_identity
        normalized_rows.append(normalized_item)
    return normalized_rows


def _load_json_artifact(path: str) -> dict[str, Any]:
    if not path:
        return {"present": False, "parsed": False, "payload": {}, "error": "missing_path"}
    file_path = Path(path)
    if not file_path.exists():
        return {"present": False, "parsed": False, "payload": {}, "error": "file_not_found"}
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"present": True, "parsed": False, "payload": {}, "error": str(exc)}
    return {
        "present": True,
        "parsed": isinstance(payload, dict),
        "payload": payload if isinstance(payload, dict) else {},
        "error": "",
    }


def _extract_metrics_dict(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    nested = payload.get("metrics")
    if isinstance(nested, dict):
        return nested
    if any(isinstance(v, (int, float)) for v in payload.values()):
        return payload
    return {}


def _is_nonempty_stage_evidence_value(field_name: str, value: Any) -> bool:
    if field_name == "stage2_artifact_validation":
        if not isinstance(value, dict):
            return False
        status = str(value.get("validator_status", "") or "").strip().lower()
        script = str(value.get("validator_script", "") or "").strip()
        report_path = str(value.get("validation_report_path", "") or "").strip()
        try:
            raw_exit_code = value.get("validator_exit_code", 1)
            exit_code = int(raw_exit_code if raw_exit_code is not None else 1)
        except Exception:
            exit_code = 1
        return bool(script and report_path and status == "passed" and exit_code == 0)
    if field_name == "hypothesis_faithful_validation":
        return _validate_stage2_hypothesis_faithful_validation(value).get("ready", False)
    if field_name == "tuning_history":
        return _validate_stage3_tuning_history(value).get("ready", False)
    if field_name == "best_config":
        return _validate_stage3_best_config(value).get("ready", False)
    if field_name == "exploration_manifest":
        return _validate_stage4_exploration_manifest(value).get("ready", False)
    if field_name in {"novelty_note"}:
        return _validate_stage4_novelty_note(value).get("ready", False)
    if field_name == "multi_dataset_validation":
        return _validate_stage4_multi_dataset_validation(value).get("ready", False)
    if field_name == "ablation_table":
        return _validate_stage5_ablation_table(value).get("ready", False)
    if field_name == "component_comparison":
        return _validate_stage5_component_comparison(value).get("ready", False)
    if field_name == "controlled_fairness_check":
        return _validate_stage5_controlled_fairness_check(value).get("ready", False)
    if isinstance(value, dict):
        return bool(value)
    if isinstance(value, list):
        return len(value) > 0
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None


def _validate_stage2_hypothesis_faithful_validation(value: Any) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(value, dict) or not value:
        return {
            "ready": False,
            "errors": [
                "stage2_real_dataset_validation_hypothesis_faithful_validation_not_dict"
            ],
        }

    status = str(value.get("status", "") or "").strip().lower()
    if status not in {"passed", "failed_method_faithfulness"}:
        errors.append(
            "stage2_real_dataset_validation_hypothesis_faithful_validation_status_invalid"
        )

    core_components_raw = value.get("core_hypothesis_components")
    executed_components_raw = value.get("executed_components")
    missing_components_raw = value.get("missing_critical_components")
    proxy_components_raw = value.get("proxy_or_placeholder_components")
    evidence = value.get("evidence")
    summary = str(value.get("summary", "") or "").strip()

    def _normalize_string_list(raw: Any) -> list[str]:
        if not isinstance(raw, list):
            return []
        return [str(item).strip() for item in raw if str(item).strip()]

    core_components = _normalize_string_list(core_components_raw)
    executed_components = _normalize_string_list(executed_components_raw)
    missing_components = _normalize_string_list(missing_components_raw)
    proxy_components = _normalize_string_list(proxy_components_raw)

    if not core_components:
        errors.append(
            "stage2_real_dataset_validation_hypothesis_faithful_validation_core_components_missing"
        )
    if not executed_components:
        errors.append(
            "stage2_real_dataset_validation_hypothesis_faithful_validation_executed_components_missing"
        )
    if not isinstance(missing_components_raw, list):
        errors.append(
            "stage2_real_dataset_validation_hypothesis_faithful_validation_missing_critical_components_not_list"
        )
    elif status == "passed" and missing_components:
        errors.append(
            "stage2_real_dataset_validation_hypothesis_faithful_validation_missing_critical_components_not_empty"
        )
    if not isinstance(proxy_components_raw, list):
        errors.append(
            "stage2_real_dataset_validation_hypothesis_faithful_validation_proxy_or_placeholder_components_not_list"
        )
    elif status == "passed" and proxy_components:
        errors.append(
            "stage2_real_dataset_validation_hypothesis_faithful_validation_proxy_or_placeholder_components_not_empty"
        )
    elif status == "failed_method_faithfulness" and not (
        missing_components or proxy_components
    ):
        errors.append(
            "stage2_real_dataset_validation_hypothesis_faithful_validation_failure_signals_missing"
        )

    executed_component_set = set(executed_components)
    for component in core_components:
        if component not in executed_component_set:
            errors.append(
                "stage2_real_dataset_validation_hypothesis_faithful_validation_core_component_not_executed:"
                f"{component}"
            )

    if not isinstance(evidence, dict):
        errors.append(
            "stage2_real_dataset_validation_hypothesis_faithful_validation_evidence_not_dict"
        )
    else:
        entrypoints = _normalize_string_list(evidence.get("entrypoints"))
        metrics_payload = evidence.get("metrics")
        metrics = _normalize_string_list(metrics_payload)
        if not metrics and isinstance(metrics_payload, dict):
            has_numeric_metric = any(
                _metric_value_is_numeric(metric_value)
                for metric_value in metrics_payload.values()
            )
            if has_numeric_metric:
                metrics = [
                    str(metric_name).strip()
                    for metric_name, metric_value in metrics_payload.items()
                    if str(metric_name).strip()
                    and _metric_value_is_numeric(metric_value)
                ]
        if not entrypoints:
            errors.append(
                "stage2_real_dataset_validation_hypothesis_faithful_validation_entrypoints_missing"
            )
        if not metrics:
            errors.append(
                "stage2_real_dataset_validation_hypothesis_faithful_validation_metrics_missing"
            )

    if not summary:
        errors.append(
            "stage2_real_dataset_validation_hypothesis_faithful_validation_summary_missing"
        )

    return {
        "ready": len(errors) == 0,
        "errors": errors,
    }


def _validate_stage3_baseline_comparison(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or not value:
        return {
            "ready": False,
            "errors": [],
        }

    errors: list[str] = []
    candidate_origin = str(value.get("candidate_origin", "") or "").strip().lower()
    baseline_origin = str(value.get("baseline_origin", "") or "").strip().lower()
    allowed_origins = {"measured_real_experiment", "literature_reference"}

    if candidate_origin not in allowed_origins:
        errors.append(
            "stage3_systematic_tuning_baseline_comparison_candidate_origin_invalid"
        )
    if baseline_origin not in allowed_origins:
        errors.append(
            "stage3_systematic_tuning_baseline_comparison_baseline_origin_invalid"
        )

    if candidate_origin == "measured_real_experiment" and not str(
        value.get("candidate_run_ref", "") or ""
    ).strip():
        errors.append(
            "stage3_systematic_tuning_baseline_comparison_candidate_run_ref_missing"
        )
    if candidate_origin == "literature_reference" and not str(
        value.get("candidate_citation", "") or value.get("candidate_url", "") or ""
    ).strip():
        errors.append(
            "stage3_systematic_tuning_baseline_comparison_candidate_citation_missing"
        )

    if baseline_origin == "measured_real_experiment" and not str(
        value.get("baseline_run_ref", "") or ""
    ).strip():
        errors.append(
            "stage3_systematic_tuning_baseline_comparison_baseline_run_ref_missing"
        )
    if baseline_origin == "literature_reference" and not str(
        value.get("baseline_citation", "") or value.get("baseline_url", "") or ""
    ).strip():
        errors.append(
            "stage3_systematic_tuning_baseline_comparison_baseline_citation_missing"
        )

    if bool(value.get("synthetic", False)) or bool(value.get("generated", False)):
        errors.append("stage3_systematic_tuning_baseline_comparison_marked_generated")

    return {
        "ready": len(errors) == 0,
        "errors": errors,
    }


def _validate_stage3_tuning_history(value: Any) -> dict[str, Any]:
    errors: list[str] = []
    if isinstance(value, list):
        if not value:
            return {
                "ready": False,
                "errors": [
                    "stage3_systematic_tuning_tuning_history_not_nonempty"
                ],
            }
        valid_rows = 0
        for item in value:
            if not isinstance(item, dict):
                continue
            if any(isinstance(v, (int, float)) for v in item.values()):
                valid_rows += 1
        if valid_rows == 0:
            errors.append(
                "stage3_systematic_tuning_tuning_history_no_numeric_trials"
            )
        return {
            "ready": len(errors) == 0,
            "errors": errors,
        }

    if not isinstance(value, dict) or not value:
        return {
            "ready": False,
            "errors": [
                "stage3_systematic_tuning_tuning_history_not_list_or_dict"
            ],
        }

    count_keys = ("runs", "trials", "attempts", "searches")
    positive_count_found = False
    for key in count_keys:
        raw = value.get(key)
        if isinstance(raw, (int, float)) and raw > 0:
            positive_count_found = True
            break
    if not positive_count_found:
        errors.append("stage3_systematic_tuning_tuning_history_count_missing")

    return {
        "ready": len(errors) == 0,
        "errors": errors,
    }


def _validate_stage4_exploration_manifest(value: Any) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(value, dict) or not value:
        return {
            "ready": False,
            "errors": [
                "stage4_research_exploration_exploration_manifest_not_nonempty_dict"
            ],
        }

    descriptor_keys = (
        "variant",
        "exploration_type",
        "modification",
        "change_summary",
        "summary",
    )
    descriptors = [
        str(value.get(key, "") or "").strip().lower()
        for key in descriptor_keys
        if str(value.get(key, "") or "").strip()
    ]
    if not descriptors:
        errors.append(
            "stage4_research_exploration_exploration_manifest_descriptor_missing"
        )
        return {
            "ready": False,
            "errors": errors,
        }

    tuning_only_markers = {
        "tuning",
        "hyperparameter_tuning",
        "lr_sweep",
        "learning_rate_sweep",
        "batch_size_sweep",
        "optimizer_sweep",
        "epoch_sweep",
    }
    if all(item in tuning_only_markers for item in descriptors):
        errors.append(
            "stage4_research_exploration_exploration_manifest_tuning_only"
        )

    return {
        "ready": len(errors) == 0,
        "errors": errors,
    }


def _validate_stage3_best_config(value: Any) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(value, dict) or not value:
        return {
            "ready": False,
            "errors": [
                "stage3_systematic_tuning_best_config_not_nonempty_dict"
            ],
        }

    has_named_key = any(str(key).strip() for key in value.keys())
    has_signal = any(
        isinstance(v, (int, float, str, bool)) and str(v).strip()
        for v in value.values()
    )
    nested_metrics = value.get("metrics")
    if isinstance(nested_metrics, dict) and any(
        isinstance(v, (int, float)) for v in nested_metrics.values()
    ):
        has_signal = True

    if not has_named_key or not has_signal:
        errors.append("stage3_systematic_tuning_best_config_missing_parameters")

    return {
        "ready": len(errors) == 0,
        "errors": errors,
    }


def _validate_stage4_novelty_note(value: Any) -> dict[str, Any]:
    errors: list[str] = []
    placeholder_texts = {"n/a", "na", "none", "todo", "tbd", "unknown"}

    if isinstance(value, str):
        normalized = value.strip()
        if not normalized:
            return {
                "ready": False,
                "errors": ["stage4_research_exploration_novelty_note_empty"],
            }
        words = [part for part in normalized.split() if part.strip()]
        if normalized.lower() in placeholder_texts:
            errors.append("stage4_research_exploration_novelty_note_placeholder")
        if len(words) < 6:
            errors.append("stage4_research_exploration_novelty_note_too_brief")
        return {
            "ready": len(errors) == 0,
            "errors": errors,
        }

    if not isinstance(value, dict) or not value:
        return {
            "ready": False,
            "errors": ["stage4_research_exploration_novelty_note_not_string_or_dict"],
        }

    summary = str(value.get("summary", "") or "").strip()
    if not summary:
        errors.append("stage4_research_exploration_novelty_note_summary_missing")
    else:
        words = [part for part in summary.split() if part.strip()]
        if summary.lower() in placeholder_texts:
            errors.append("stage4_research_exploration_novelty_note_placeholder")
        if len(words) < 6:
            errors.append("stage4_research_exploration_novelty_note_too_brief")

    return {
        "ready": len(errors) == 0,
        "errors": errors,
    }


def _validate_stage5_controlled_fairness_check(value: Any) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(value, dict) or not value:
        return {
            "ready": False,
            "errors": [
                "stage5_component_ablation_controlled_fairness_check_not_dict"
            ],
        }

    same_dataset = value.get("same_dataset")
    same_budget = value.get("same_budget")
    summary = str(value.get("summary", "") or "").strip()

    if same_dataset is not True:
        errors.append(
            "stage5_component_ablation_controlled_fairness_check_same_dataset_not_true"
        )
    if same_budget is not True:
        errors.append(
            "stage5_component_ablation_controlled_fairness_check_same_budget_not_true"
        )
    if not summary:
        errors.append(
            "stage5_component_ablation_controlled_fairness_check_summary_missing"
        )

    return {
        "ready": len(errors) == 0,
        "errors": errors,
    }


def _validate_stage4_multi_dataset_validation(value: Any) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(value, list) or not value:
        return {
            "ready": False,
            "errors": [
                "stage4_research_exploration_multi_dataset_validation_not_nonempty_list"
            ],
        }

    valid_rows = 0
    for item in value:
        if not isinstance(item, dict):
            continue
        dataset = str(
            item.get("dataset", "")
            or item.get("dataset_name", "")
            or item.get("dataset_id", "")
            or item.get("source", "")
        ).strip()
        has_numeric_metric = any(isinstance(v, (int, float)) for v in item.values())
        metrics = item.get("metrics")
        if isinstance(metrics, dict) and any(
            isinstance(v, (int, float)) for v in metrics.values()
        ):
            has_numeric_metric = True
        if dataset and has_numeric_metric:
            valid_rows += 1

    if valid_rows == 0:
        errors.append(
            "stage4_research_exploration_multi_dataset_validation_no_structured_metric_rows"
        )

    return {
        "ready": len(errors) == 0,
        "errors": errors,
    }


def _validate_stage5_ablation_table(value: Any) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(value, list) or not value:
        return {
            "ready": False,
            "errors": [
                "stage5_component_ablation_ablation_table_not_nonempty_list"
            ],
        }

    valid_rows = 0
    for item in value:
        if not isinstance(item, dict):
            continue
        component = str(item.get("component", "") or item.get("name", "") or "").strip()
        has_numeric_signal = any(isinstance(v, (int, float)) for v in item.values())
        if component and has_numeric_signal:
            valid_rows += 1

    if valid_rows == 0:
        errors.append(
            "stage5_component_ablation_ablation_table_no_structured_numeric_rows"
        )

    return {
        "ready": len(errors) == 0,
        "errors": errors,
    }


def _validate_stage5_component_comparison(value: Any) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(value, dict) or not value:
        return {
            "ready": False,
            "errors": [
                "stage5_component_ablation_component_comparison_not_nonempty_dict"
            ],
        }

    valid_components = 0
    for component_name, component_payload in value.items():
        if not str(component_name).strip() or not isinstance(component_payload, dict):
            continue
        has_numeric_signal = any(
            isinstance(v, (int, float)) for v in component_payload.values()
        )
        summary = str(component_payload.get("summary", "") or "").strip()
        if has_numeric_signal or summary:
            valid_components += 1

    if valid_components == 0:
        errors.append(
            "stage5_component_ablation_component_comparison_no_structured_comparisons"
        )

    return {
        "ready": len(errors) == 0,
        "errors": errors,
    }


def build_artifact_file_status_model(payload: Any) -> ArtifactFileStatus:
    return ArtifactFileStatus.model_validate(payload if isinstance(payload, dict) else {})


def normalize_artifact_file_status_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(build_artifact_file_status_model(payload))


def build_artifact_probe_model(payload: Any) -> ArtifactProbe:
    return ArtifactProbe.model_validate(payload if isinstance(payload, dict) else {})


def normalize_artifact_probe_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(build_artifact_probe_model(payload))


def build_artifact_validation_result_model(payload: Any) -> ArtifactValidationResult:
    return ArtifactValidationResult.model_validate(
        payload if isinstance(payload, dict) else {}
    )


def normalize_artifact_validation_result_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(build_artifact_validation_result_model(payload))


class ArtifactValidator:
    build_empty_artifact_probe = staticmethod(build_empty_artifact_probe)
    probe_required_artifacts = staticmethod(probe_required_artifacts)
    read_first_available_artifact = staticmethod(read_first_available_artifact)
    validate_artifact_content = staticmethod(validate_artifact_content)
    build_artifact_file_status_model = staticmethod(build_artifact_file_status_model)
    normalize_artifact_file_status_payload = staticmethod(
        normalize_artifact_file_status_payload
    )
    build_artifact_probe_model = staticmethod(build_artifact_probe_model)
    normalize_artifact_probe_payload = staticmethod(normalize_artifact_probe_payload)
    build_artifact_validation_result_model = staticmethod(
        build_artifact_validation_result_model
    )
    normalize_artifact_validation_result_payload = staticmethod(
        normalize_artifact_validation_result_payload
    )
    summarize_artifact_probe = staticmethod(summarize_artifact_probe)
    artifact_probe_has_structured_activity = staticmethod(
        artifact_probe_has_structured_activity
    )
    artifact_probe_has_recovery_signal = staticmethod(
        artifact_probe_has_recovery_signal
    )
    build_artifact_validation_summary = staticmethod(build_artifact_validation_summary)
    build_stage_artifact_validation_contract = staticmethod(
        build_stage_artifact_validation_contract
    )
    validate_dataset_manifest_payload = staticmethod(validate_dataset_manifest_payload)
    validate_run_manifest_payload = staticmethod(validate_run_manifest_payload)
    validate_stage_run_manifest_evidence = staticmethod(
        validate_stage_run_manifest_evidence
    )
