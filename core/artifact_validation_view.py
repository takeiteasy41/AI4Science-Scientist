from __future__ import annotations

from typing import Any


def build_artifact_validation_view(*, artifact_validation: Any) -> dict[str, Any]:
    artifact_validation = (
        artifact_validation if isinstance(artifact_validation, dict) else {}
    )
    details = (
        artifact_validation.get("details", {})
        if isinstance(artifact_validation.get("details", {}), dict)
        else {}
    )
    metrics_info = (
        details.get("metrics_json", {})
        if isinstance(details.get("metrics_json", {}), dict)
        else {}
    )
    run_manifest_validation = (
        details.get("run_manifest_json", {})
        if isinstance(details.get("run_manifest_json", {}), dict)
        else {}
    )
    missing_artifacts = (
        artifact_validation.get("missing", [])
        if isinstance(artifact_validation.get("missing", []), list)
        else []
    )
    missing_artifacts = [
        str(item).strip()
        for item in missing_artifacts
        if item is not None and str(item).strip()
    ]
    stage_evidence_missing_fields = (
        run_manifest_validation.get("stage_evidence_missing_fields", [])
        if isinstance(run_manifest_validation.get("stage_evidence_missing_fields", []), list)
        else []
    )
    stage_evidence_missing_fields = [
        str(item).strip()
        for item in stage_evidence_missing_fields
        if item is not None and str(item).strip()
    ]
    stage_evidence = (
        run_manifest_validation.get("stage_evidence", {})
        if isinstance(run_manifest_validation.get("stage_evidence", {}), dict)
        else {}
    )

    return {
        "schema_valid": bool(artifact_validation.get("schema_valid", False)),
        "files_present": bool(artifact_validation.get("files_present", False)),
        "missing_artifacts": missing_artifacts,
        "details": details,
        "metrics_info": metrics_info,
        "has_numeric_metrics": bool(metrics_info.get("has_numeric_metrics", False)),
        "run_manifest_validation": run_manifest_validation,
        "run_manifest_ready": bool(run_manifest_validation.get("ready", False)),
        "run_manifest_stage_evidence_ready": bool(
            run_manifest_validation.get("stage_evidence_ready", False)
        ),
        "run_manifest_stage_evidence_missing_fields": stage_evidence_missing_fields,
        "run_manifest_stage_evidence": stage_evidence,
    }
