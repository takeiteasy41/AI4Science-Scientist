from __future__ import annotations

from copy import deepcopy
from typing import Any

from core.experiment_artifact_contracts import (
    build_stage_artifact_dir,
    build_stage_validation_report_path,
    build_stage_validator_script_path,
    try_extract_artifact_scope_id,
)
from core.stage_registry import normalize_stage


METRIC_ALIASES = {
    "tm-score": "tm_score",
    "tm_score": "tm_score",
    "rmsd": "rmsd_mean",
    "rmsd_mean": "rmsd_mean",
    "reconstruction_rmsd_angstrom": "rmsd_mean",
    "global_reconstruction_rmsd_angstrom": "rmsd_mean",
    "local_reconstruction_rmsd_angstrom": "rmsd_mean",
    "recon_rmsd_mean": "rmsd_mean",
    "recon_rmsd_angstrom": "rmsd_mean",
    "rmse": "rmse",
    "accuracy": "accuracy",
    "loss": "loss",
    "clash_score_mean": "clash_score_mean",
}

LOWER_IS_BETTER_METRICS = {
    "rmsd_mean",
    "rmse",
    "loss",
    "clash_score_mean",
}


def _normalize_metric_name(value: Any) -> str:
    metric = str(value or "").strip().lower()
    if not metric:
        return ""
    return METRIC_ALIASES.get(metric, metric)


def _extract_numeric_metric(metrics: Any, metric_name: Any) -> float | None:
    normalized_metrics = metrics if isinstance(metrics, dict) else {}
    normalized_metric = _normalize_metric_name(metric_name)
    if not normalized_metric:
        return None

    candidate_names = [normalized_metric]
    if normalized_metric == "rmsd_mean":
        candidate_names.extend(
            [
                "rmsd",
                "reconstruction_rmsd_angstrom",
                "global_reconstruction_rmsd_angstrom",
                "local_reconstruction_rmsd_angstrom",
                "recon_rmsd_mean",
                "recon_rmsd_angstrom",
            ]
        )

    for candidate_name in candidate_names:
        candidate_value = normalized_metrics.get(candidate_name)
        if isinstance(candidate_value, (int, float)):
            return float(candidate_value)
        if isinstance(candidate_value, list) and candidate_value:
            last_value = candidate_value[-1]
            if isinstance(last_value, (int, float)):
                return float(last_value)
        if isinstance(candidate_value, dict):
            for key in ("final", "value", "mean"):
                nested_value = candidate_value.get(key)
                if isinstance(nested_value, (int, float)):
                    return float(nested_value)
    return None


def _extract_baseline_citation(selected_target: dict[str, Any]) -> str:
    paper_doi = str(selected_target.get("paper_doi", "") or "").strip()
    if paper_doi:
        return f"doi:{paper_doi}"
    return ""


def _build_candidate_run_ref(
    *,
    stage_name: str,
    run_id: str,
    existing_baseline_comparison: dict[str, Any],
) -> str:
    existing_run_ref = str(
        existing_baseline_comparison.get("candidate_run_ref", "") or ""
    ).strip()
    if existing_run_ref:
        return existing_run_ref
    normalized_stage = normalize_stage(stage_name) or stage_name or "stage3_systematic_tuning"
    normalized_run_id = str(run_id or "").strip() or "unknown_run"
    return f"/workspace/project/results/{normalized_stage}/{normalized_run_id}"


def _infer_artifact_scope_id_from_manifest(payload: dict[str, Any]) -> str:
    if not isinstance(payload, dict):
        return ""
    candidates: list[str] = []
    stage_artifact_dir = str(payload.get("stage_artifact_dir", "") or "").strip()
    if stage_artifact_dir:
        candidates.append(stage_artifact_dir)
    canonical_paths = (
        payload.get("canonical_artifact_paths", {})
        if isinstance(payload.get("canonical_artifact_paths", {}), dict)
        else {}
    )
    for value in canonical_paths.values():
        normalized = str(value or "").strip()
        if normalized:
            candidates.append(normalized)
    for candidate in candidates:
        artifact_scope_id = try_extract_artifact_scope_id(candidate)
        if artifact_scope_id:
            return artifact_scope_id
    return ""


def _normalize_stage3_measured_baseline_comparison(
    baseline_comparison: Any,
    *,
    payload: dict[str, Any],
) -> dict[str, Any]:
    normalized = dict(baseline_comparison) if isinstance(baseline_comparison, dict) else {}
    if not normalized:
        return {}

    artifact_scope_id = _infer_artifact_scope_id_from_manifest(payload)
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


def _normalize_stage3_validation_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    top_level_validation = (
        payload.get("validation", {})
        if isinstance(payload.get("validation", {}), dict)
        else {}
    )
    stage_evidence = (
        payload.get("stage_evidence", {})
        if isinstance(payload.get("stage_evidence", {}), dict)
        else {}
    )
    nested_validation = (
        stage_evidence.get("validation", {})
        if isinstance(stage_evidence.get("validation", {}), dict)
        else {}
    )
    merged = {
        **nested_validation,
        **top_level_validation,
    }
    artifact_scope_id = _infer_artifact_scope_id_from_manifest(payload)
    if not str(merged.get("validator_script", "") or "").strip():
        merged["validator_script"] = build_stage_validator_script_path(
            "stage3_systematic_tuning",
            artifact_scope_id=artifact_scope_id,
        )
    if not str(merged.get("validation_report_path", "") or "").strip():
        merged["validation_report_path"] = build_stage_validation_report_path(
            "stage3_systematic_tuning",
            artifact_scope_id=artifact_scope_id,
        )
    if "validator_status" not in merged:
        merged["validator_status"] = "pending"
    if "validator_exit_code" not in merged:
        merged["validator_exit_code"] = None
    return merged


def _normalize_stage4_multi_dataset_validation(
    value: Any,
) -> list[dict[str, Any]] | Any:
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


def build_stage3_baseline_comparison(
    *,
    stage_name: Any,
    run_id: Any,
    metrics: Any,
    benchmark_evidence_bundle: Any,
    objective_context: Any = None,
    existing_baseline_comparison: Any = None,
) -> dict[str, Any]:
    normalized_stage = normalize_stage(stage_name)
    if normalized_stage != "stage3_systematic_tuning":
        return {}

    bundle = benchmark_evidence_bundle if isinstance(benchmark_evidence_bundle, dict) else {}
    selected_target = (
        bundle.get("selected_target", {})
        if isinstance(bundle.get("selected_target", {}), dict)
        else {}
    )
    if not selected_target:
        return {}

    metric_name = _normalize_metric_name(
        selected_target.get("metric")
        or (
            objective_context.get("target_metric", "")
            if isinstance(objective_context, dict)
            else ""
        )
        or (
            objective_context.get("primary_metric", "")
            if isinstance(objective_context, dict)
            else ""
        )
    )
    if not metric_name:
        return {}

    candidate_score = _extract_numeric_metric(metrics, metric_name)
    existing_comparison = (
        existing_baseline_comparison
        if isinstance(existing_baseline_comparison, dict)
        else {}
    )
    if candidate_score is None:
        for key in ("candidate_score", "stage3_metric"):
            raw_value = existing_comparison.get(key)
            if isinstance(raw_value, (int, float)):
                candidate_score = float(raw_value)
                break
    if candidate_score is None:
        return {}

    try:
        baseline_score = float(selected_target.get("score"))
    except Exception:
        baseline_score = None
    if baseline_score is None:
        for key in ("baseline_score", "stage2_metric"):
            raw_value = existing_comparison.get(key)
            if isinstance(raw_value, (int, float)):
                baseline_score = float(raw_value)
                break
    if baseline_score is None:
        return {}

    baseline_url = str(selected_target.get("source_url", "") or "").strip()
    baseline_citation = (
        str(existing_comparison.get("baseline_citation", "") or "").strip()
        or _extract_baseline_citation(selected_target)
    )
    if not baseline_url and not baseline_citation:
        return {}

    score_delta = candidate_score - baseline_score
    candidate_beats_baseline = (
        candidate_score < baseline_score
        if metric_name in LOWER_IS_BETTER_METRICS
        else candidate_score > baseline_score
    )

    baseline_comparison = dict(existing_comparison)
    baseline_comparison.update(
        {
            "metric": metric_name,
            "candidate_score": round(candidate_score, 6),
            "baseline_score": round(baseline_score, 6),
            "score_delta": round(score_delta, 6),
            "candidate_beats_baseline": candidate_beats_baseline,
            "candidate_origin": "measured_real_experiment",
            "candidate_run_ref": _build_candidate_run_ref(
                stage_name=normalized_stage,
                run_id=str(run_id or ""),
                existing_baseline_comparison=existing_comparison,
            ),
            "baseline_origin": "literature_reference",
            "baseline_citation": baseline_citation,
            "baseline_url": baseline_url,
            "baseline_model_name": str(
                selected_target.get("model_name", "") or ""
            ).strip(),
            "baseline_source_type": str(
                selected_target.get("source_type", "") or ""
            ).strip(),
            "baseline_dataset": str(selected_target.get("dataset", "") or "").strip(),
            "baseline_split": str(selected_target.get("split", "") or "").strip(),
            "comparability": str(
                selected_target.get("comparability", "") or ""
            ).strip(),
            "confidence": str(selected_target.get("confidence", "") or "").strip(),
            "claim_ceiling": str(bundle.get("claim_ceiling", "") or "").strip(),
            "resolution_status": str(
                bundle.get("resolution_status", "") or ""
            ).strip(),
            "resolution_reason": str(
                bundle.get("resolution_reason", "") or ""
            ).strip(),
        }
    )
    return baseline_comparison


def inject_stage3_baseline_comparison_into_run_manifest(
    run_manifest_payload: Any,
    *,
    current_stage: Any,
    run_id: Any,
    metrics: Any,
    benchmark_evidence_bundle: Any,
    objective_context: Any = None,
) -> dict[str, Any]:
    if not isinstance(run_manifest_payload, dict):
        return {}

    normalized_payload = deepcopy(run_manifest_payload)
    manifest_stage = normalize_stage(
        normalized_payload.get("stage_name", "") or normalized_payload.get("stage", "")
    )
    resolved_stage = manifest_stage or normalize_stage(current_stage)
    if resolved_stage != "stage3_systematic_tuning":
        return normalized_payload

    stage_evidence = (
        dict(normalized_payload.get("stage_evidence", {}))
        if isinstance(normalized_payload.get("stage_evidence", {}), dict)
        else {}
    )
    existing_baseline_comparison = (
        stage_evidence.get("baseline_comparison", {})
        if isinstance(stage_evidence.get("baseline_comparison", {}), dict)
        else (
            normalized_payload.get("baseline_comparison", {})
            if isinstance(normalized_payload.get("baseline_comparison", {}), dict)
            else {}
        )
    )
    normalized_existing_baseline_comparison = _normalize_stage3_measured_baseline_comparison(
        existing_baseline_comparison,
        payload=normalized_payload,
    )

    baseline_comparison = build_stage3_baseline_comparison(
        stage_name=resolved_stage,
        run_id=run_id,
        metrics=metrics,
        benchmark_evidence_bundle=benchmark_evidence_bundle,
        objective_context=objective_context,
        existing_baseline_comparison=normalized_existing_baseline_comparison,
    )
    if not baseline_comparison:
        baseline_comparison = normalized_existing_baseline_comparison

    if baseline_comparison:
        stage_evidence["baseline_comparison"] = baseline_comparison
    if "validation" in stage_evidence:
        stage_evidence.pop("validation", None)
    normalized_payload["stage_evidence"] = stage_evidence
    normalized_payload["validation"] = _normalize_stage3_validation_payload(
        normalized_payload
    )
    return normalized_payload


def inject_stage4_multi_dataset_validation_into_run_manifest(
    run_manifest_payload: Any,
    *,
    current_stage: Any,
) -> dict[str, Any]:
    if not isinstance(run_manifest_payload, dict):
        return {}

    normalized_payload = deepcopy(run_manifest_payload)
    manifest_stage = normalize_stage(
        normalized_payload.get("stage_name", "") or normalized_payload.get("stage", "")
    )
    resolved_stage = manifest_stage or normalize_stage(current_stage)
    if resolved_stage != "stage4_research_exploration":
        return normalized_payload

    stage_evidence = (
        dict(normalized_payload.get("stage_evidence", {}))
        if isinstance(normalized_payload.get("stage_evidence", {}), dict)
        else {}
    )
    existing_multi_dataset_validation = stage_evidence.get(
        "multi_dataset_validation",
        normalized_payload.get("multi_dataset_validation", []),
    )
    normalized_multi_dataset_validation = _normalize_stage4_multi_dataset_validation(
        existing_multi_dataset_validation
    )
    if isinstance(normalized_multi_dataset_validation, list):
        stage_evidence["multi_dataset_validation"] = normalized_multi_dataset_validation
    normalized_payload["stage_evidence"] = stage_evidence
    return normalized_payload


__all__ = [
    "build_stage3_baseline_comparison",
    "inject_stage4_multi_dataset_validation_into_run_manifest",
    "inject_stage3_baseline_comparison_into_run_manifest",
]
