from __future__ import annotations

from typing import Any

from core.project_reviewer_contract import build_project_reviewer_contract_for_llm
from core.stage_runtime_config import build_stage_runtime_config


_MAX_TEXT_ITEMS = 8
_MAX_TEXT_CHARS = 1200


def _normalize_text(value: Any, *, limit: int = _MAX_TEXT_CHARS) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        return ""
    return normalized[:limit]


def _normalize_text_list(
    value: Any,
    *,
    limit_items: int = _MAX_TEXT_ITEMS,
    limit_chars: int = _MAX_TEXT_CHARS,
) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized: list[str] = []
    for item in value:
        text = _normalize_text(item, limit=limit_chars)
        if text:
            normalized.append(text)
        if len(normalized) >= limit_items:
            break
    return normalized


def _normalize_code_entrypoint_list(
    value: Any,
    *,
    limit_items: int = 16,
    limit_chars: int = 4000,
) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized: list[str] = []
    for item in value:
        if isinstance(item, dict):
            text = _normalize_text(
                item.get("path", "") or item.get("entrypoint", "") or item.get("command", ""),
                limit=limit_chars,
            )
        else:
            text = _normalize_text(item, limit=limit_chars)
        if text:
            normalized.append(text)
        if len(normalized) >= limit_items:
            break
    return normalized


def _extract_code_entrypoints(
    *,
    code_entrypoints: Any = None,
    run_manifest_payload: Any = None,
) -> list[str]:
    explicit = _normalize_code_entrypoint_list(
        code_entrypoints,
        limit_items=16,
        limit_chars=4000,
    )
    if explicit:
        return explicit
    run_manifest = run_manifest_payload if isinstance(run_manifest_payload, dict) else {}
    return _normalize_code_entrypoint_list(
        run_manifest.get("code_entrypoints", []),
        limit_items=16,
        limit_chars=4000,
    )


def build_reviewer_input_package(
    *,
    run_id: Any,
    review_round: Any,
    current_stage: Any,
    artifact_scope_id: Any = "",
    hypothesis: Any = "",
    objective_summary: Any = "",
    stage_goal: Any = "",
    review_budget: Any = None,
    review_round_limit: Any = None,
    code_entrypoints: Any = None,
    run_manifest_payload: Any = None,
    canonical_artifact_paths: Any = None,
    artifact_validation_summary: Any = None,
    artifact_probe_summary: Any = None,
    validation_design_review: Any = None,
    runtime_fingerprint: Any = None,
    executor_summary: Any = "",
    commands_run_summary: Any = None,
    selected_log_excerpts: Any = None,
) -> dict[str, Any]:
    runtime_config = build_stage_runtime_config(
        current_stage,
        artifact_scope_id=str(artifact_scope_id or "").strip(),
    )
    stage_requirement = (
        runtime_config.get("stage_requirement", {})
        if isinstance(runtime_config.get("stage_requirement", {}), dict)
        else {}
    )
    contract = (
        stage_requirement.get("contract", {})
        if isinstance(stage_requirement.get("contract", {}), dict)
        else {}
    )
    reviewer_requirement = (
        runtime_config.get("reviewer_requirement", {})
        if isinstance(runtime_config.get("reviewer_requirement", {}), dict)
        else {}
    )
    artifact_schema = (
        runtime_config.get("artifact_schema", {})
        if isinstance(runtime_config.get("artifact_schema", {}), dict)
        else {}
    )
    normalized_canonical_artifact_paths = (
        canonical_artifact_paths
        if isinstance(canonical_artifact_paths, dict)
        else artifact_schema.get("canonical_artifact_paths", {})
    )
    if not isinstance(normalized_canonical_artifact_paths, dict):
        normalized_canonical_artifact_paths = {}

    stage_artifact_paths = {
        "stage_artifact_dir": _normalize_text(
            artifact_schema.get("stage_artifact_dir", ""),
            limit=4000,
        ),
        "stage_generated_dir": _normalize_text(
            artifact_schema.get("stage_generated_dir", ""),
            limit=4000,
        ),
        "validator_script_path": _normalize_text(
            artifact_schema.get("validator_script_path", ""),
            limit=4000,
        ),
        "validation_report_path": _normalize_text(
            artifact_schema.get("validation_report_path", ""),
            limit=4000,
        ),
    }

    reviewer_contract = (
        reviewer_requirement.get("reviewer_contract", {})
        if isinstance(reviewer_requirement.get("reviewer_contract", {}), dict)
        else {}
    )

    try:
        normalized_review_round = max(1, int(review_round))
    except (TypeError, ValueError):
        normalized_review_round = 1
    try:
        normalized_review_round_limit = max(
            1,
            int(
                review_round_limit
                if review_round_limit is not None
                else reviewer_requirement.get("max_rounds", 2) or 2
            ),
        )
    except (TypeError, ValueError):
        normalized_review_round_limit = 2
    try:
        normalized_review_budget = int(
            review_budget
            if review_budget is not None
            else max(0, normalized_review_round_limit - normalized_review_round + 1)
        )
    except (TypeError, ValueError):
        normalized_review_budget = max(0, normalized_review_round_limit - normalized_review_round + 1)

    normalized_commands_run_summary = []
    if isinstance(commands_run_summary, list):
        normalized_commands_run_summary = _normalize_text_list(
            commands_run_summary,
            limit_items=12,
            limit_chars=800,
        )
    else:
        single_command_summary = _normalize_text(commands_run_summary, limit=1200)
        if single_command_summary:
            normalized_commands_run_summary = [single_command_summary]

    return {
        "schema_version": "codex_reviewer_input_package_v1",
        "run_id": _normalize_text(run_id, limit=200) or "unknown_run",
        "review_round": normalized_review_round,
        "current_stage": _normalize_text(runtime_config.get("stage", ""), limit=200),
        "artifact_scope_id": _normalize_text(artifact_scope_id, limit=300),
        "hypothesis": _normalize_text(hypothesis, limit=6000),
        "objective_summary": _normalize_text(objective_summary, limit=3000),
        "stage_goal": _normalize_text(
            stage_goal or contract.get("goal", ""),
            limit=3000,
        ),
        "review_budget": normalized_review_budget,
        "review_round_limit": normalized_review_round_limit,
        "stage_specific_reviewer_focus": _normalize_text(
            reviewer_requirement.get("stage_specific_focus", ""),
            limit=3000,
        ),
        "project_reviewer_contract_for_llm": build_project_reviewer_contract_for_llm(
            reviewer_contract
        ),
        "stage_artifact_paths": stage_artifact_paths,
        "stage_generated_dir": stage_artifact_paths["stage_generated_dir"],
        "code_entrypoints": _extract_code_entrypoints(
            code_entrypoints=code_entrypoints,
            run_manifest_payload=run_manifest_payload,
        ),
        "canonical_artifact_paths": {
            str(key): _normalize_text(value, limit=4000)
            for key, value in normalized_canonical_artifact_paths.items()
            if _normalize_text(key, limit=200)
        },
        "artifact_validation_summary": (
            artifact_validation_summary
            if isinstance(artifact_validation_summary, dict)
            else {}
        ),
        "artifact_probe_summary": (
            artifact_probe_summary if isinstance(artifact_probe_summary, dict) else {}
        ),
        "validation_design_review": (
            validation_design_review
            if isinstance(validation_design_review, dict)
            else {}
        ),
        "runtime_fingerprint": (
            runtime_fingerprint if isinstance(runtime_fingerprint, dict) else {}
        ),
        "executor_summary": _normalize_text(executor_summary, limit=3000),
        "commands_run_summary": normalized_commands_run_summary,
        "selected_log_excerpts": _normalize_text_list(
            selected_log_excerpts,
            limit_items=8,
            limit_chars=1200,
        ),
    }
