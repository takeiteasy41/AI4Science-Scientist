from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from core.codex_run_layout import (
    build_codex_run_host_status_path,
    build_codex_run_summary_path,
    build_codex_runs_root,
)
from core.experiment_artifact_contracts import (
    build_canonical_artifact_paths,
    build_experiment_results_dir,
    build_stage_artifact_dir,
    build_stage_validation_report_path,
)
from core.experiment_stage_contracts import EXPERIMENT_STAGE_ORDER


_NUMERIC_METRIC_PRIORITY = (
    "improvement",
    "rmsd",
    "clash",
    "energy",
    "accuracy",
    "f1",
    "auc",
    "loss",
    "runtime",
    "memory",
)


def _workspace_to_host_path(path_text: Any, *, project_root: Path) -> Path:
    normalized = str(path_text or "").strip()
    if not normalized:
        return Path("")
    normalized = normalized.replace("\\", "/")
    prefix = "/workspace/project/"
    if normalized.startswith(prefix):
        relative = normalized[len(prefix) :].strip("/")
        return project_root.joinpath(*Path(relative).parts)
    candidate = Path(str(path_text)).expanduser()
    if candidate.is_absolute():
        return candidate
    return project_root / candidate


def _read_json_dict(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


def _trim_text(text: Any, *, limit: int = 1200) -> str:
    normalized = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(normalized) <= limit:
        return normalized
    return normalized[: limit - 3].rstrip() + "..."


def _extract_markdown_section(markdown_text: str, heading: str) -> str:
    if not isinstance(markdown_text, str) or not markdown_text.strip():
        return ""
    pattern = re.compile(
        rf"^##\s+{re.escape(heading)}\s*$\n(.*?)(?=^##\s+|\Z)",
        re.IGNORECASE | re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(markdown_text)
    if not match:
        return ""
    return _trim_text(match.group(1))


def _extract_metrics_dict(
    metrics_payload: dict[str, Any],
    fallback_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if isinstance(metrics_payload.get("metrics", {}), dict):
        return dict(metrics_payload.get("metrics", {}))
    fallback = fallback_payload if isinstance(fallback_payload, dict) else {}
    if isinstance(fallback.get("measured_metrics", {}), dict):
        return dict(fallback.get("measured_metrics", {}))
    return {
        str(key).strip(): value
        for key, value in metrics_payload.items()
        if str(key).strip()
        and isinstance(value, (int, float))
        and not isinstance(value, bool)
    }


def _select_key_metrics(metrics: dict[str, Any], *, limit: int = 8) -> dict[str, Any]:
    if not isinstance(metrics, dict):
        return {}
    numeric_items = [
        (str(key).strip(), value)
        for key, value in metrics.items()
        if str(key).strip()
        and isinstance(value, (int, float))
        and not isinstance(value, bool)
    ]
    if not numeric_items:
        return {}

    def _sort_key(item: tuple[str, Any]) -> tuple[int, str]:
        name = item[0].lower()
        priority = next(
            (idx for idx, token in enumerate(_NUMERIC_METRIC_PRIORITY) if token in name),
            len(_NUMERIC_METRIC_PRIORITY),
        )
        return (priority, name)

    return {
        key: value
        for key, value in sorted(numeric_items, key=_sort_key)[:limit]
    }


def _build_stage_workspace_paths(
    stage_name: str,
    *,
    artifact_scope_id: str,
) -> dict[str, str]:
    stage_dir = build_stage_artifact_dir(stage_name, artifact_scope_id=artifact_scope_id)
    return {
        "stage_artifact_dir": stage_dir,
        "metrics_json": f"{stage_dir}/metrics.json",
        "dataset_manifest_json": f"{stage_dir}/dataset_manifest.json",
        "run_manifest_json": f"{stage_dir}/run_manifest.json",
        "report_md": f"{stage_dir}/report.md",
        "validation_report_json": build_stage_validation_report_path(
            stage_name,
            artifact_scope_id=artifact_scope_id,
        ),
    }


def _build_stage_bundle(
    stage_name: str,
    *,
    artifact_scope_id: str,
    project_root: Path,
) -> dict[str, Any]:
    workspace_paths = _build_stage_workspace_paths(
        stage_name,
        artifact_scope_id=artifact_scope_id,
    )
    host_paths = {
        key: str(_workspace_to_host_path(value, project_root=project_root))
        for key, value in workspace_paths.items()
    }
    metrics_payload = _read_json_dict(Path(host_paths["metrics_json"]))
    run_manifest_payload = _read_json_dict(Path(host_paths["run_manifest_json"]))
    dataset_manifest_payload = _read_json_dict(Path(host_paths["dataset_manifest_json"]))
    report_text = _read_text(Path(host_paths["report_md"]))
    metrics = _extract_metrics_dict(metrics_payload, fallback_payload=run_manifest_payload)
    if not (metrics_payload or run_manifest_payload or dataset_manifest_payload or report_text):
        return {}
    return {
        "stage_name": stage_name,
        "workspace_paths": workspace_paths,
        "host_paths": host_paths,
        "metrics_payload": metrics_payload,
        "run_manifest_payload": run_manifest_payload,
        "dataset_manifest_payload": dataset_manifest_payload,
        "report_text": report_text,
        "metrics": metrics,
        "key_metrics": _select_key_metrics(metrics),
        "report_excerpt": _trim_text(report_text),
        "final_status": str(run_manifest_payload.get("final_status", "") or "").strip(),
    }


def _collect_entrypoint_entries(stage_bundles: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    seen: set[str] = set()
    entries: list[dict[str, str]] = []
    for stage_name in (
        "stage5_component_ablation",
        "stage4_research_exploration",
        "stage3_systematic_tuning",
        "stage2_real_dataset_validation",
        "stage1_basic_validation",
    ):
        bundle = stage_bundles.get(stage_name, {})
        if not bundle:
            continue
        run_manifest_payload = bundle.get("run_manifest_payload", {})
        candidate_paths: list[str] = []
        if isinstance(run_manifest_payload.get("code_entrypoints", []), list):
            candidate_paths.extend(
                str(item).strip()
                for item in run_manifest_payload.get("code_entrypoints", [])
                if str(item).strip()
            )
        execution_context = (
            run_manifest_payload.get("execution_context", {})
            if isinstance(run_manifest_payload.get("execution_context", {}), dict)
            else {}
        )
        for key in ("reused_stage2_entrypoint", "reused_stage4_entrypoint"):
            value = str(execution_context.get(key, "") or "").strip()
            if value:
                candidate_paths.append(value)
        for path_text in candidate_paths:
            if path_text in seen:
                continue
            seen.add(path_text)
            entries.append(
                {
                    "original_path": path_text,
                    "relative_path": f"generated/{Path(path_text).name}",
                }
            )
    return entries


def _build_parameter_summary(
    *,
    current_stage_bundle: dict[str, Any],
) -> dict[str, Any]:
    run_manifest_payload = (
        current_stage_bundle.get("run_manifest_payload", {})
        if isinstance(current_stage_bundle.get("run_manifest_payload", {}), dict)
        else {}
    )
    execution_context = (
        run_manifest_payload.get("execution_context", {})
        if isinstance(run_manifest_payload.get("execution_context", {}), dict)
        else {}
    )
    metrics = (
        current_stage_bundle.get("metrics", {})
        if isinstance(current_stage_bundle.get("metrics", {}), dict)
        else {}
    )
    parameters: list[dict[str, str]] = []
    for name, value, evidence in (
        ("stage_name", run_manifest_payload.get("stage_name", ""), "run_manifest.stage_name"),
        ("gpu_mode", execution_context.get("gpu_mode", ""), "run_manifest.execution_context.gpu_mode"),
        ("resolved_sandbox", execution_context.get("resolved_sandbox", ""), "run_manifest.execution_context.resolved_sandbox"),
        ("compute_backend", execution_context.get("compute_backend", ""), "run_manifest.execution_context.compute_backend"),
        ("compute_device", execution_context.get("compute_device", ""), "run_manifest.execution_context.compute_device"),
        ("top_k_templates", metrics.get("top_k_templates"), "metrics.top_k_templates"),
        ("consensus_threshold_angstrom", metrics.get("consensus_threshold_angstrom"), "metrics.consensus_threshold_angstrom"),
    ):
        normalized_value = str(value).strip() if value is not None else ""
        if not normalized_value:
            continue
        parameters.append(
            {
                "name": name,
                "value": normalized_value,
                "evidence": evidence,
            }
        )
    return {
        "extraction_method": "host_terminal_packaging",
        "entrypoints": [
            str(item.get("original_path", "") or "").strip()
            for item in _collect_entrypoint_entries(
                {current_stage_bundle.get("stage_name", ""): current_stage_bundle}
            )
            if str(item.get("original_path", "") or "").strip()
        ],
        "parameters": parameters,
        "notes": [
            "Host-side terminal packaging summarized persisted execution context without reopening executor containers."
        ],
    }


def _build_paper_facing_hypothesis(
    *,
    accepted_hypothesis: str,
    stage4_bundle: dict[str, Any],
    stage5_bundle: dict[str, Any],
) -> dict[str, Any]:
    stage4_evidence = (
        stage4_bundle.get("run_manifest_payload", {}).get("stage_evidence", {})
        if isinstance(stage4_bundle.get("run_manifest_payload", {}), dict)
        and isinstance(
            stage4_bundle.get("run_manifest_payload", {}).get("stage_evidence", {}),
            dict,
        )
        else {}
    )
    stage5_evidence = (
        stage5_bundle.get("run_manifest_payload", {}).get("stage_evidence", {})
        if isinstance(stage5_bundle.get("run_manifest_payload", {}), dict)
        and isinstance(
            stage5_bundle.get("run_manifest_payload", {}).get("stage_evidence", {}),
            dict,
        )
        else {}
    )
    novelty_note = (
        stage4_evidence.get("novelty_note", {})
        if isinstance(stage4_evidence.get("novelty_note", {}), dict)
        else {}
    )
    component_comparison = (
        stage5_evidence.get("component_comparison", {})
        if isinstance(stage5_evidence.get("component_comparison", {}), dict)
        else {}
    )
    parts = [str(accepted_hypothesis or "").strip()]
    interpretation = str(novelty_note.get("interpretation", "") or "").strip()
    if interpretation:
        parts.append(f"Stage 4 found that {interpretation}")
    if component_comparison:
        parts.append(
            "Stage 5 then isolated the multi-template branch effect and the disagreement-gate effect under matched dataset and candidate-pool controls."
        )
    summary = " ".join(part for part in parts if part).strip()
    return {
        "text": summary or str(accepted_hypothesis or "").strip(),
        "source": "host_terminal_packaging",
        "reconciliation_notes": [
            note
            for note in (
                str(novelty_note.get("summary", "") or "").strip(),
                str(
                    component_comparison.get("consensus_branch", {}).get("summary", "")
                    if isinstance(component_comparison.get("consensus_branch", {}), dict)
                    else ""
                ).strip(),
                str(
                    component_comparison.get("disagreement_gate", {}).get("summary", "")
                    if isinstance(component_comparison.get("disagreement_gate", {}), dict)
                    else ""
                ).strip(),
            )
            if note
        ],
    }


def _build_paper_ready_final_closure_legacy_fallback(
    *,
    hypothesis: str,
    experiment_id: str,
    run_id: str,
    artifact_scope_id: str,
    project_root: Path,
    experiment_results: dict[str, Any],
) -> dict[str, Any]:
    result_payload = experiment_results if isinstance(experiment_results, dict) else {}
    execution_stage = (
        result_payload.get("stages", {}).get("execution", {})
        if isinstance(result_payload.get("stages", {}), dict)
        and isinstance(result_payload.get("stages", {}).get("execution", {}), dict)
        else {}
    )
    current_stage = str(
        result_payload.get("stage_snapshot", {}).get("current_stage", "")
        if isinstance(result_payload.get("stage_snapshot", {}), dict)
        else execution_stage.get("current_stage", "")
    ).strip() or "stage5_component_ablation"

    stage_bundles: dict[str, dict[str, Any]] = {}
    for stage_name in (
        stage_name
        for stage_name in EXPERIMENT_STAGE_ORDER
        if stage_name != "completed"
    ):
        bundle = _build_stage_bundle(
            stage_name,
            artifact_scope_id=artifact_scope_id,
            project_root=project_root,
        )
        if bundle:
            stage_bundles[stage_name] = bundle

    current_stage_bundle = stage_bundles.get(current_stage, {})
    if not current_stage_bundle:
        return {}

    stage4_bundle = stage_bundles.get("stage4_research_exploration", {})
    stage5_bundle = stage_bundles.get("stage5_component_ablation", current_stage_bundle)
    current_stage_evidence = (
        current_stage_bundle.get("run_manifest_payload", {}).get("stage_evidence", {})
        if isinstance(current_stage_bundle.get("run_manifest_payload", {}), dict)
        and isinstance(
            current_stage_bundle.get("run_manifest_payload", {}).get("stage_evidence", {}),
            dict,
        )
        else {}
    )
    current_metrics = (
        current_stage_bundle.get("metrics", {})
        if isinstance(current_stage_bundle.get("metrics", {}), dict)
        else {}
    )
    execution_context = (
        current_stage_bundle.get("run_manifest_payload", {}).get("execution_context", {})
        if isinstance(current_stage_bundle.get("run_manifest_payload", {}), dict)
        and isinstance(
            current_stage_bundle.get("run_manifest_payload", {}).get("execution_context", {}),
            dict,
        )
        else {}
    )
    artifact_path_index = {
        "experiment_id": experiment_id,
        "run_id": run_id,
        "artifact_scope_id": artifact_scope_id,
        "workspace_scope_dir": build_experiment_results_dir(artifact_scope_id=artifact_scope_id),
        "host_scope_dir": str(project_root / "results" / artifact_scope_id),
        "canonical_artifacts": build_canonical_artifact_paths(
            artifact_scope_id=artifact_scope_id
        ),
        "host_run": {
            "run_summary_json": str(
                build_codex_run_summary_path(run_id, project_root=project_root)
            ),
            "host_status_json": str(
                build_codex_run_host_status_path(run_id, project_root=project_root)
            ),
            "codex_run_root": str(build_codex_runs_root(project_root=project_root) / run_id),
            "reviewer_parsed_output_json": str(
                execution_stage.get("reviewer", {}).get("artifacts", {}).get("parsed_output_json", "")
                if isinstance(execution_stage.get("reviewer", {}), dict)
                and isinstance(
                    execution_stage.get("reviewer", {}).get("artifacts", {}),
                    dict,
                )
                else ""
            ).strip(),
            "current_stage_context_json": str(
                execution_stage.get("artifacts", {}).get("current_stage_context_json", "")
                if isinstance(execution_stage.get("artifacts", {}), dict)
                else ""
            ).strip(),
            "artifact_validation_summary_json": str(
                execution_stage.get("artifacts", {}).get("artifact_validation_summary_json", "")
                if isinstance(execution_stage.get("artifacts", {}), dict)
                else ""
            ).strip(),
        },
        "stages": {
            stage_name: {
                "workspace_paths": bundle.get("workspace_paths", {}),
                "host_paths": bundle.get("host_paths", {}),
            }
            for stage_name, bundle in stage_bundles.items()
        },
    }
    stage_metrics_summary = {
        stage_name: {
            "final_status": bundle.get("final_status", ""),
            "key_metrics": bundle.get("key_metrics", {}),
            "report_excerpt": bundle.get("report_excerpt", ""),
            "artifact_paths": bundle.get("workspace_paths", {}),
        }
        for stage_name, bundle in stage_bundles.items()
    }
    stage4_evidence = (
        stage4_bundle.get("run_manifest_payload", {}).get("stage_evidence", {})
        if isinstance(stage4_bundle.get("run_manifest_payload", {}), dict)
        and isinstance(
            stage4_bundle.get("run_manifest_payload", {}).get("stage_evidence", {}),
            dict,
        )
        else {}
    )
    stage5_evidence = (
        stage5_bundle.get("run_manifest_payload", {}).get("stage_evidence", {})
        if isinstance(stage5_bundle.get("run_manifest_payload", {}), dict)
        and isinstance(
            stage5_bundle.get("run_manifest_payload", {}).get("stage_evidence", {}),
            dict,
        )
        else {}
    )
    return {
        "schema_version": "paper_ready_final_closure_v1",
        "packaging_source": "host_terminal_completed_packaging",
        "paper_facing_final_hypothesis": _build_paper_facing_hypothesis(
            accepted_hypothesis=hypothesis,
            stage4_bundle=stage4_bundle,
            stage5_bundle=stage5_bundle,
        ),
        "executed_parameter_summary": _build_parameter_summary(
            current_stage_bundle=current_stage_bundle
        ),
        "executable_sources": {
            "bundle_dir": str(
                _workspace_to_host_path(
                    current_stage_bundle.get("workspace_paths", {}).get("stage_artifact_dir", ""),
                    project_root=project_root,
                )
                / "generated"
            ),
            "entries": _collect_entrypoint_entries(stage_bundles),
        },
        "final_result_summary": {
            "stage_name": current_stage,
            "metrics": current_metrics,
            "observed_device": str(
                execution_context.get("compute_device", "")
                or execution_context.get("compute_backend", "")
                or ""
            ).strip(),
            "runtime_seconds": current_metrics.get("runtime_seconds"),
            "reviewer_verdict": str(
                execution_stage.get("host_status", {}).get("reviewer_verdict", "")
                if isinstance(execution_stage.get("host_status", {}), dict)
                else ""
            ).strip(),
            "implementation_review_gate_status": str(
                execution_stage.get("host_status", {}).get("implementation_review_gate_status", "")
                if isinstance(execution_stage.get("host_status", {}), dict)
                else ""
            ).strip(),
            "host_next_action": str(
                execution_stage.get("host_status", {}).get("host_next_action", "")
                if isinstance(execution_stage.get("host_status", {}), dict)
                else ""
            ).strip(),
        },
        "stage_metrics_summary": stage_metrics_summary,
        "stage4_exploration_summary": {
            "exploration_manifest": stage4_evidence.get("exploration_manifest", {}),
            "novelty_note": stage4_evidence.get("novelty_note", {}),
            "multi_dataset_validation": stage4_evidence.get("multi_dataset_validation", []),
            "report_insight": _extract_markdown_section(
                stage4_bundle.get("report_text", ""),
                "Insight",
            ),
        },
        "ablation_summary": {
            "ablation_table": current_stage_evidence.get("ablation_table", []),
            "component_comparison": current_stage_evidence.get("component_comparison", {}),
            "controlled_fairness_check": current_stage_evidence.get(
                "controlled_fairness_check",
                {},
            ),
            "report_interpretation": _extract_markdown_section(
                current_stage_bundle.get("report_text", ""),
                "Interpretation",
            ),
        },
        "host_final_evidence_rows_summary": {},
        "paper_facing_evidence_overview": {},
        "artifact_path_index": artifact_path_index,
    }


def build_paper_ready_final_closure(
    *,
    hypothesis: str,
    experiment_id: str,
    run_id: str,
    artifact_scope_id: str,
    project_root: Path,
    experiment_results: dict[str, Any],
) -> dict[str, Any]:
    # Prefer the materials-handoff-derived closure so this legacy helper stays
    # aligned with the live, tested P4 host-final evidence-summary path.
    try:
        from core.experiment_materials import (
            build_experiment_materials_handoff,
            build_final_closure_from_materials_handoff,
        )

        handoff = build_experiment_materials_handoff(
            hypothesis=hypothesis,
            experiment_id=experiment_id,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
            project_root=project_root,
            experiment_results=experiment_results,
        )
        if handoff:
            final_closure = build_final_closure_from_materials_handoff(handoff)
            if final_closure:
                return final_closure
    except Exception:
        pass

    return _build_paper_ready_final_closure_legacy_fallback(
        hypothesis=hypothesis,
        experiment_id=experiment_id,
        run_id=run_id,
        artifact_scope_id=artifact_scope_id,
        project_root=project_root,
        experiment_results=experiment_results,
    )
