from __future__ import annotations

import json
from typing import Any

from core.experiment_artifact_contracts import (
    build_canonical_artifact_paths,
    build_stage_artifact_dir,
    build_stage_validation_report_path,
    build_stage_validator_script_path,
)
from core.stage_registry import normalize_stage

_STAGE2_PROXY_MARKERS = (
    "placeholder",
    "proxy-only",
    "dummy",
    "mock",
    "toy ",
    "class frozentrunk",
    "toy coordinate",
    "small local encoder",
    "compact proxy ensemble",
    "synthetic tokenizer",
    "synthetic predictor",
)
_STAGE2_PROXY_MARKER_ALLOWLIST = (
    "proxy_or_placeholder_components",
    "proxy or placeholder components",
    "no placeholder or proxy-only path used",
    "proxy-only path used",
)


def _is_stage2_validator_entrypoint(path_text: Any) -> bool:
    normalized = str(path_text or "").strip().replace("\\", "/").lower()
    return normalized.endswith("/validate_stage2_artifacts.py")


def _deepcopy_payload(value: Any) -> Any:
    return json.loads(json.dumps(value))


def _is_numeric_metric_value(value: Any) -> bool:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return True
    if isinstance(value, dict):
        for nested_key in ("value", "final", "mean"):
            nested_value = value.get(nested_key)
            if isinstance(nested_value, (int, float)) and not isinstance(
                nested_value,
                bool,
            ):
                return True
        return any(_is_numeric_metric_value(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_is_numeric_metric_value(item) for item in value)
    return False


def extract_metrics_dict(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    nested = payload.get("metrics")
    if isinstance(nested, dict):
        return nested
    if any(_is_numeric_metric_value(value) for value in payload.values()):
        return payload
    return {}


def extract_numeric_metric_keys(metrics_payload: dict[str, Any]) -> list[str]:
    metrics = extract_metrics_dict(metrics_payload)
    numeric_metric_keys: list[str] = []
    for key, value in metrics.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            numeric_metric_keys.append(str(key).strip())
            continue
        if isinstance(value, dict):
            for nested_key in ("value", "final", "mean"):
                nested_value = value.get(nested_key)
                if isinstance(nested_value, (int, float)) and not isinstance(
                    nested_value,
                    bool,
                ):
                    numeric_metric_keys.append(str(key).strip())
                    break
    return [key for key in numeric_metric_keys if key]


def normalize_dataset_source_key(source: Any) -> str:
    normalized = str(source or "").strip().lower()
    if normalized.startswith("local:"):
        normalized = normalized.split(":", 1)[1].strip()
    aliases = {
        "hf": "huggingface",
        "huggingface_hub": "huggingface",
    }
    if "ai4s_datasets" in normalized:
        return "ai4s_datasets"
    return aliases.get(normalized, normalized)


def stage2_artifacts_look_stage2_owned(
    *,
    dataset_manifest_payload: dict[str, Any],
    run_manifest_payload: dict[str, Any],
    metrics_payload: dict[str, Any],
) -> bool:
    manifest_stage = normalize_stage(
        run_manifest_payload.get("stage_name")
        or run_manifest_payload.get("stage")
        or dataset_manifest_payload.get("stage_name")
        or dataset_manifest_payload.get("stage")
        or metrics_payload.get("stage_name")
        or metrics_payload.get("stage")
        or ""
    )
    if manifest_stage == "stage2_real_dataset_validation":
        return True
    code_entrypoints = (
        run_manifest_payload.get("code_entrypoints", [])
        if isinstance(run_manifest_payload.get("code_entrypoints", []), list)
        else []
    )
    return any("/stage2/" in str(item or "").replace("\\", "/") for item in code_entrypoints)


def normalize_stage2_dataset_manifest_identity(
    dataset_manifest_payload: dict[str, Any],
    *,
    dataset_selection: dict[str, Any] | None,
) -> dict[str, Any]:
    if not isinstance(dataset_manifest_payload, dict):
        return {}
    normalized_payload = _deepcopy_payload(dataset_manifest_payload)
    selected_candidate = (
        dataset_selection.get("selected_candidate", {})
        if isinstance(dataset_selection, dict)
        and isinstance(dataset_selection.get("selected_candidate", {}), dict)
        else {}
    )
    if not selected_candidate:
        return normalized_payload

    current_data_source = (
        normalized_payload.get("data_source", {})
        if isinstance(normalized_payload.get("data_source", {}), dict)
        else {}
    )
    candidate_source_key = normalize_dataset_source_key(
        selected_candidate.get("source", "")
    )
    observed_source_key = normalize_dataset_source_key(
        current_data_source.get("source", "")
    )
    candidate_identity = {
        "source": selected_candidate.get(
            "source",
            current_data_source.get("source", ""),
        ),
        "dataset_name": selected_candidate.get(
            "dataset_name",
            current_data_source.get("dataset_name", ""),
        ),
        "dataset_id": selected_candidate.get(
            "dataset_id",
            current_data_source.get("dataset_id", ""),
        ),
        "url": selected_candidate.get("url", current_data_source.get("url", "")),
        "version": selected_candidate.get(
            "version",
            current_data_source.get("version", ""),
        ),
        "citation": selected_candidate.get(
            "citation",
            current_data_source.get("citation", ""),
        ),
        "is_synthetic": selected_candidate.get(
            "is_synthetic",
            current_data_source.get("is_synthetic"),
        ),
    }
    identity_mismatch = bool(
        candidate_source_key
        and observed_source_key
        and candidate_source_key != observed_source_key
    ) or any(
        str(current_data_source.get(field, "") or "").strip()
        and str(current_data_source.get(field, "") or "").strip()
        != str(candidate_identity.get(field, "") or "").strip()
        for field in ("dataset_name", "dataset_id")
    )
    if not identity_mismatch:
        return normalized_payload

    helper_metadata = (
        normalized_payload.get("helper_metadata", {})
        if isinstance(normalized_payload.get("helper_metadata", {}), dict)
        else {}
    )
    helper_metadata = dict(helper_metadata)
    helper_metadata["host_normalized_selected_candidate"] = {
        key: value
        for key, value in candidate_identity.items()
        if value not in {None, ""}
    }
    helper_metadata["observed_artifact_data_source"] = {
        key: current_data_source.get(key)
        for key in (
            "source",
            "dataset_name",
            "dataset_id",
            "url",
            "version",
            "citation",
            "is_synthetic",
        )
        if current_data_source.get(key) not in {None, ""}
    }
    helper_metadata["source_identity_normalized_by_host"] = True
    normalized_payload["helper_metadata"] = helper_metadata

    normalized_payload["data_source"] = {
        **current_data_source,
        **{
            key: value
            for key, value in candidate_identity.items()
            if value not in {None, ""}
        },
    }
    return normalized_payload


def normalize_stage2_canonical_artifact_paths(
    payload: dict[str, Any],
    *,
    artifact_scope_id: str,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    normalized_payload = _deepcopy_payload(payload)
    normalized_payload["canonical_artifact_paths"] = build_canonical_artifact_paths(
        include_optional=False,
        artifact_scope_id=artifact_scope_id,
    )
    return normalized_payload


def _normalize_existing_stage2_artifact_validation_value(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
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


def _normalize_existing_stage2_hypothesis_value(
    value: Any,
    *,
    run_manifest_payload: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}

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

    if (
        "executed_components" not in normalized
        and "core_hypothesis_components" in normalized
    ):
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
            run_manifest_payload.get("code_entrypoints", [])
            if isinstance(run_manifest_payload.get("code_entrypoints", []), list)
            else []
        )
        evidence["entrypoints"] = [
            str(item).strip() for item in code_entrypoints if str(item).strip()
        ]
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


def build_stage2_hypothesis_faithful_validation_payload(
    *,
    metrics_payload: dict[str, Any],
    run_manifest_payload: dict[str, Any],
    entrypoint_texts: list[str],
) -> dict[str, Any]:
    merged_text = "\n".join(text.lower() for text in entrypoint_texts if text).strip()
    placeholder_components: list[str] = []
    for raw_line in merged_text.splitlines():
        line = str(raw_line or "").strip().lower()
        if not line:
            continue
        for marker in _STAGE2_PROXY_MARKERS:
            if marker not in line:
                continue
            if any(
                allowlisted in line
                for allowlisted in _STAGE2_PROXY_MARKER_ALLOWLIST
            ):
                continue
            normalized_marker = marker.replace(" ", "_")
            if normalized_marker not in placeholder_components:
                placeholder_components.append(normalized_marker)

    components: list[str] = []
    component_markers = (
        (
            "conditional_latent_ensemble",
            ("conditionallatentensemblehead", "conditional latent ensemble", "ensemble_size"),
        ),
        (
            "apo_holo_state_conditioning",
            ("state_embed", "state_to_index", "apo_holo", "state conditioning"),
        ),
        (
            "real_structure_pair_evaluation",
            ("rmsd_after_alignment", "apo_rmsd_mean", "holo_rmsd_mean"),
        ),
        (
            "baseline_comparison",
            ("baseline_rmsd_mean", "improvement_rmsd_mean", "winner"),
        ),
    )
    for component_name, markers in component_markers:
        if any(marker in merged_text for marker in markers):
            components.append(component_name)
    if not components and entrypoint_texts:
        components.append("stage2_owned_real_data_entrypoint")

    metrics_flag = metrics_payload.get("hypothesis_faithful_validation")
    status = (
        "passed"
        if components and not placeholder_components and metrics_flag is not False
        else "failed_method_faithfulness"
    )
    missing_components = (
        [] if status == "passed" else ["faithful_stage2_hypothesis_path_unconfirmed"]
    )
    return {
        "status": status,
        "core_hypothesis_components": list(components),
        "executed_components": list(components),
        "missing_critical_components": missing_components,
        "proxy_or_placeholder_components": placeholder_components,
        "evidence": {
            "entrypoints": [
                str(item).strip()
                for item in (
                    run_manifest_payload.get("code_entrypoints", [])
                    if isinstance(run_manifest_payload.get("code_entrypoints", []), list)
                    else []
                )
                if str(item).strip() and not _is_stage2_validator_entrypoint(item)
            ],
            "metrics": extract_numeric_metric_keys(metrics_payload),
        },
        "summary": (
            "Host-normalized Stage 2 evidence from the stage-owned real-data entrypoint."
            if status == "passed"
            else (
                "Host normalization detected proxy or placeholder signals in the current "
                "Stage 2 runnable path, so hypothesis-faithful validation is not yet satisfied."
                if placeholder_components
                else "Host normalization could not confirm a complete hypothesis-faithful Stage 2 path."
            )
        ),
    }


def merge_stage2_hypothesis_faithful_validation_payload(
    *,
    existing_payload: dict[str, Any],
    inferred_payload: dict[str, Any],
) -> dict[str, Any]:
    merged_payload = dict(existing_payload) if isinstance(existing_payload, dict) else {}
    inferred = dict(inferred_payload) if isinstance(inferred_payload, dict) else {}
    inferred_status = str(inferred.get("status", "") or "").strip().lower()
    existing_status = str(merged_payload.get("status", "") or "").strip().lower()
    inferred_passed = inferred_status == "passed"
    inferred_failed = inferred_status == "failed_method_faithfulness"
    existing_passed = existing_status == "passed"

    for key, value in inferred.items():
        if key == "evidence":
            existing_evidence = (
                merged_payload.get("evidence", {})
                if isinstance(merged_payload.get("evidence", {}), dict)
                else {}
            )
            merged_payload["evidence"] = {
                **value,
                **existing_evidence,
            }
            continue
        if key in {
            "missing_critical_components",
            "proxy_or_placeholder_components",
        }:
            if inferred_passed:
                merged_payload[key] = list(value) if isinstance(value, list) else []
            elif inferred_failed and (existing_passed or not merged_payload.get(key)):
                merged_payload[key] = value
            continue
        if key == "status":
            if inferred_passed or not existing_status or (existing_passed and inferred_failed):
                merged_payload[key] = value
            continue
        if key == "summary":
            if inferred_passed and existing_status != "passed":
                merged_payload[key] = value
                continue
            if inferred_failed and (
                existing_passed
                or not str(merged_payload.get("summary", "") or "").strip()
            ):
                merged_payload[key] = value
                continue
        if not merged_payload.get(key):
            merged_payload[key] = value

    if inferred_passed:
        merged_payload["status"] = "passed"
        merged_payload["missing_critical_components"] = list(
            inferred.get("missing_critical_components", [])
            if isinstance(inferred.get("missing_critical_components", []), list)
            else []
        )
        merged_payload["proxy_or_placeholder_components"] = list(
            inferred.get("proxy_or_placeholder_components", [])
            if isinstance(inferred.get("proxy_or_placeholder_components", []), list)
            else []
        )
        if not str(merged_payload.get("summary", "") or "").strip():
            merged_payload["summary"] = str(inferred.get("summary", "") or "").strip()
    elif inferred_failed and existing_passed:
        merged_payload["status"] = "failed_method_faithfulness"
        if not str(merged_payload.get("summary", "") or "").strip():
            merged_payload["summary"] = str(inferred.get("summary", "") or "").strip()
    return merged_payload


def build_stage2_artifact_validation_payload(
    *,
    run_manifest_payload: dict[str, Any],
    artifact_scope_id: str,
    validation_report_payload: dict[str, Any] | None = None,
    validation_report_is_stale: bool = False,
    validator_status_override: str = "",
    validator_exit_code_override: Any = None,
    validation_report_path_override: str = "",
) -> dict[str, Any]:
    stage_evidence = (
        run_manifest_payload.get("stage_evidence", {})
        if isinstance(run_manifest_payload.get("stage_evidence", {}), dict)
        else {}
    )
    existing_payload = {}
    if isinstance(stage_evidence.get("stage2_artifact_validation", {}), dict):
        existing_payload = dict(stage_evidence.get("stage2_artifact_validation", {}))
    elif isinstance(run_manifest_payload.get("stage2_artifact_validation", {}), dict):
        existing_payload = dict(run_manifest_payload.get("stage2_artifact_validation", {}))
    existing_payload = _normalize_existing_stage2_artifact_validation_value(
        existing_payload
    )

    validator_script_path = build_stage_validator_script_path(
        "stage2_real_dataset_validation",
        artifact_scope_id=artifact_scope_id,
    )
    validation_report_path = (
        str(validation_report_path_override or "").strip()
        or build_stage_validation_report_path(
            "stage2_real_dataset_validation",
            artifact_scope_id=artifact_scope_id,
        )
    )
    normalized_payload = {
        **existing_payload,
        "validator_script": validator_script_path,
        "validation_report_path": validation_report_path,
    }

    override_status = str(validator_status_override or "").strip().lower()
    if override_status:
        normalized_payload["validator_status"] = override_status
        normalized_payload["validator_exit_code"] = validator_exit_code_override
        return normalized_payload

    report_payload = (
        validation_report_payload if isinstance(validation_report_payload, dict) else {}
    )
    report_status = str(report_payload.get("status", "") or "").strip().lower()
    report_ok = bool(report_payload.get("ok", False))
    if report_ok or report_status == "passed":
        if validation_report_is_stale:
            normalized_payload["validator_status"] = "pending"
            normalized_payload["validator_exit_code"] = None
            return normalized_payload
        normalized_payload["validator_status"] = "passed"
        normalized_payload["validator_exit_code"] = 0
        return normalized_payload

    if report_status:
        normalized_payload["validator_status"] = report_status
        normalized_payload["validator_exit_code"] = report_payload.get(
            "validator_exit_code",
            1,
        )
        return normalized_payload

    existing_status = str(
        normalized_payload.get("validator_status", "") or ""
    ).strip().lower()
    if existing_status:
        return normalized_payload

    normalized_payload["validator_status"] = "pending"
    normalized_payload["validator_exit_code"] = None
    return normalized_payload


def apply_stage2_validation_result(
    *,
    run_manifest_payload: dict[str, Any],
    artifact_scope_id: str,
    validator_status: str,
    validator_exit_code: Any,
    validation_report_path: str = "",
) -> dict[str, Any]:
    normalized_run_manifest = (
        _deepcopy_payload(run_manifest_payload)
        if isinstance(run_manifest_payload, dict)
        else {}
    )
    if not isinstance(normalized_run_manifest, dict):
        return {}
    stage_evidence = (
        normalized_run_manifest.get("stage_evidence", {})
        if isinstance(normalized_run_manifest.get("stage_evidence", {}), dict)
        else {}
    )
    stage_evidence = dict(stage_evidence)
    stage_evidence["stage2_artifact_validation"] = build_stage2_artifact_validation_payload(
        run_manifest_payload=normalized_run_manifest,
        artifact_scope_id=artifact_scope_id,
        validator_status_override=validator_status,
        validator_exit_code_override=validator_exit_code,
        validation_report_path_override=validation_report_path,
    )
    normalized_run_manifest["stage_evidence"] = stage_evidence
    normalized_run_manifest.pop("stage2_artifact_validation", None)
    return normalized_run_manifest


def normalize_stage2_artifacts(
    *,
    dataset_manifest_payload: dict[str, Any],
    run_manifest_payload: dict[str, Any],
    metrics_payload: dict[str, Any],
    artifact_scope_id: str,
    dataset_selection: dict[str, Any] | None = None,
    entrypoint_texts: list[str] | None = None,
    validation_report_payload: dict[str, Any] | None = None,
    validation_report_is_stale: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if not stage2_artifacts_look_stage2_owned(
        dataset_manifest_payload=dataset_manifest_payload,
        run_manifest_payload=run_manifest_payload,
        metrics_payload=metrics_payload,
    ):
        return dataset_manifest_payload, run_manifest_payload

    normalized_dataset_manifest = normalize_stage2_dataset_manifest_identity(
        dataset_manifest_payload,
        dataset_selection=dataset_selection,
    )
    normalized_dataset_manifest = normalize_stage2_canonical_artifact_paths(
        normalized_dataset_manifest,
        artifact_scope_id=artifact_scope_id,
    )
    selection_helper = (
        normalized_dataset_manifest.get("selection_helper", {})
        if isinstance(normalized_dataset_manifest.get("selection_helper", {}), dict)
        else {}
    )
    selection_helper = dict(selection_helper)
    selection_helper["plan_output_path"] = (
        f"{build_stage_artifact_dir('stage2_real_dataset_validation', artifact_scope_id=artifact_scope_id)}/dataset_selection_plan.json"
    )
    normalized_dataset_manifest["selection_helper"] = selection_helper

    normalized_run_manifest = (
        _deepcopy_payload(run_manifest_payload)
        if isinstance(run_manifest_payload, dict)
        else {}
    )
    if not isinstance(normalized_run_manifest, dict):
        return normalized_dataset_manifest, run_manifest_payload
    normalized_run_manifest = normalize_stage2_canonical_artifact_paths(
        normalized_run_manifest,
        artifact_scope_id=artifact_scope_id,
    )
    stage_evidence = (
        normalized_run_manifest.get("stage_evidence", {})
        if isinstance(normalized_run_manifest.get("stage_evidence", {}), dict)
        else {}
    )
    stage_evidence = dict(stage_evidence)
    stage_evidence["stage2_artifact_validation"] = build_stage2_artifact_validation_payload(
        run_manifest_payload=normalized_run_manifest,
        artifact_scope_id=artifact_scope_id,
        validation_report_payload=validation_report_payload,
        validation_report_is_stale=validation_report_is_stale,
    )

    existing_hypothesis_payload = (
        stage_evidence.get("hypothesis_faithful_validation", {})
        if isinstance(stage_evidence.get("hypothesis_faithful_validation", {}), dict)
        else {}
    )
    if not existing_hypothesis_payload and isinstance(
        normalized_run_manifest.get("hypothesis_faithful_validation", {}),
        dict,
    ):
        existing_hypothesis_payload = dict(
            normalized_run_manifest.get("hypothesis_faithful_validation", {})
        )
    existing_hypothesis_payload = _normalize_existing_stage2_hypothesis_value(
        existing_hypothesis_payload,
        run_manifest_payload=normalized_run_manifest,
    )

    inferred_hypothesis_payload = build_stage2_hypothesis_faithful_validation_payload(
        metrics_payload=metrics_payload,
        run_manifest_payload=normalized_run_manifest,
        entrypoint_texts=list(entrypoint_texts or []),
    )
    stage_evidence["hypothesis_faithful_validation"] = (
        merge_stage2_hypothesis_faithful_validation_payload(
            existing_payload=existing_hypothesis_payload,
            inferred_payload=inferred_hypothesis_payload,
        )
    )
    normalized_run_manifest["stage_evidence"] = stage_evidence
    normalized_run_manifest.pop("stage2_artifact_validation", None)
    normalized_run_manifest.pop("hypothesis_faithful_validation", None)
    if not str(normalized_run_manifest.get("final_status", "") or "").strip():
        normalized_run_manifest["final_status"] = "executed_real_dataset_validation"
    if not isinstance(normalized_run_manifest.get("package_changes", []), list):
        normalized_run_manifest["package_changes"] = []
    return normalized_dataset_manifest, normalized_run_manifest
