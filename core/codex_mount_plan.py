from __future__ import annotations

from pathlib import Path
from typing import Any

from core.codex_run_layout import (
    build_codex_executor_workspace_copy_dir,
    build_codex_reviewer_workspace_copy_dir,
    build_codex_stage_executor_workspace_copy_dir,
    build_codex_stage_reviewer_workspace_copy_dir,
    build_codex_run_dir,
)
from core.codex_workspace_policy import (
    CONTAINER_AI4S_DATASETS_ROOT,
    CONTAINER_EXPERIMENT_RESULTS_ROOT,
    CONTAINER_PROJECT_ROOT,
    CONTAINER_RESULTS_ROOT,
    CONTAINER_TMP_ROOT,
    normalize_codex_workspace_role,
)
from core.experiment_artifact_contracts import normalize_artifact_scope_id


def _resolve_project_root(project_root: Any | None = None) -> Path:
    if project_root is None:
        return Path(__file__).resolve().parents[1]
    return Path(project_root).resolve()


def _resolve_workspace_copy_dir(
    run_id: Any,
    *,
    role: str,
    stage_name: Any | None = None,
    project_root: Any | None = None,
    executor_session_index: int = 1,
    reviewer_round_index: int = 1,
) -> Path:
    if str(stage_name or "").strip():
        if role == "reviewer":
            return build_codex_stage_reviewer_workspace_copy_dir(
                run_id,
                stage_name,
                reviewer_round_index,
                project_root=project_root,
            )
        return build_codex_stage_executor_workspace_copy_dir(
            run_id,
            stage_name,
            project_root=project_root,
        )
    if role == "reviewer":
        return build_codex_reviewer_workspace_copy_dir(
            run_id,
            reviewer_round_index,
            project_root=project_root,
        )
    return build_codex_executor_workspace_copy_dir(
        run_id,
        executor_session_index,
        project_root=project_root,
    )


def build_codex_mount_plan(
    *,
    run_id: Any,
    artifact_scope_id: Any,
    role: Any = "executor",
    stage_name: Any | None = None,
    project_root: Any | None = None,
    executor_session_index: int = 1,
    executor_attempt_index: int = 1,
    reviewer_round_index: int = 1,
) -> dict[str, Any]:
    normalized_role = normalize_codex_workspace_role(role)
    normalized_scope_id = normalize_artifact_scope_id(artifact_scope_id)
    normalized_run_id = str(run_id or "").strip() or "unknown_run"
    resolved_project_root = _resolve_project_root(project_root)

    workspace_copy_dir = _resolve_workspace_copy_dir(
        normalized_run_id,
        role=normalized_role,
        stage_name=stage_name,
        project_root=resolved_project_root,
        executor_session_index=executor_session_index,
        reviewer_round_index=reviewer_round_index,
    )
    codex_run_dir = build_codex_run_dir(
        normalized_run_id,
        project_root=resolved_project_root,
    )

    results_permission = (
        "read_only"
        if normalized_role == "reviewer"
        else "artifact_scope_subtree_writable"
    )
    results_write_scope = (
        ""
        if normalized_role == "reviewer"
        else (
            f"{CONTAINER_RESULTS_ROOT}/{normalized_scope_id}"
            if normalized_scope_id
            else CONTAINER_RESULTS_ROOT
        )
    )
    datasets_permission = "read_only" if normalized_role == "reviewer" else "writable"
    datasets_write_scope = "" if normalized_role == "reviewer" else CONTAINER_AI4S_DATASETS_ROOT
    experiment_results_permission = (
        "review_round_subtree_writable"
        if normalized_role == "reviewer"
        else "run_subtree_writable"
    )
    experiment_results_write_scope = (
        (
            f"{CONTAINER_EXPERIMENT_RESULTS_ROOT}/codex_runs/{normalized_run_id}/stages/{str(stage_name or '').strip()}/reviewer/review_{max(1, int(reviewer_round_index or 1)):02d}"
            if str(stage_name or "").strip()
            else f"{CONTAINER_EXPERIMENT_RESULTS_ROOT}/codex_runs/{normalized_run_id}/reviewer/round_{max(1, int(reviewer_round_index or 1)):02d}"
        )
        if normalized_role == "reviewer"
        else f"{CONTAINER_EXPERIMENT_RESULTS_ROOT}/codex_runs/{normalized_run_id}"
    )

    mounts = [
        {
            "name": "workspace_copy",
            "host_path": str(workspace_copy_dir),
            "container_path": CONTAINER_PROJECT_ROOT,
            "mode": "bind",
            "permission": "read_only",
            "write_scope": "none",
        },
        {
            "name": "results_root",
            "host_path": str(resolved_project_root / "results"),
            "container_path": CONTAINER_RESULTS_ROOT,
            "mode": "bind",
            "permission": results_permission,
            "write_scope": results_write_scope,
        },
        {
            "name": "experiment_results_root",
            "host_path": str(resolved_project_root / "experiment_results"),
            "container_path": CONTAINER_EXPERIMENT_RESULTS_ROOT,
            "mode": "bind",
            "permission": experiment_results_permission,
            "write_scope": experiment_results_write_scope,
        },
        {
            "name": "ai4s_datasets_root",
            "host_path": str(resolved_project_root / "ai4s_datasets"),
            "container_path": CONTAINER_AI4S_DATASETS_ROOT,
            "mode": "bind",
            "permission": datasets_permission,
            "write_scope": datasets_write_scope,
        },
    ]

    return {
        "schema_version": "codex_mount_plan_v1",
        "run_id": normalized_run_id,
        "artifact_scope_id": normalized_scope_id,
        "role": normalized_role,
        "project_root": str(resolved_project_root),
        "workspace_copy_dir": str(workspace_copy_dir),
        "stage_name": str(stage_name or "").strip(),
        "executor_session_index": int(executor_session_index or 1)
        if normalized_role == "executor"
        else 0,
        "executor_attempt_index": int(executor_attempt_index or 1)
        if normalized_role == "executor"
        else 0,
        "codex_run_dir": str(codex_run_dir),
        "mounts": mounts,
        "container_paths": {
            "project_root": CONTAINER_PROJECT_ROOT,
            "results_root": CONTAINER_RESULTS_ROOT,
            "experiment_results_root": CONTAINER_EXPERIMENT_RESULTS_ROOT,
            "ai4s_datasets_root": CONTAINER_AI4S_DATASETS_ROOT,
            "tmp_root": CONTAINER_TMP_ROOT,
        },
        "ephemeral_paths": [
            CONTAINER_TMP_ROOT,
            "/tmp",
            "/var/tmp",
        ],
    }


def render_dry_run_mount_summary(plan: dict[str, Any] | None) -> str:
    payload = plan if isinstance(plan, dict) else {}
    role = str(payload.get("role", "") or "").strip() or "executor"
    run_id = str(payload.get("run_id", "") or "").strip() or "unknown_run"
    artifact_scope_id = str(payload.get("artifact_scope_id", "") or "").strip() or "none"
    lines = [
        f"Codex mount plan ({role}):",
        f"- run_id: {run_id}",
        f"- artifact_scope_id: {artifact_scope_id}",
        f"- workspace_copy: {str(payload.get('workspace_copy_dir', '') or '').strip()} -> {CONTAINER_PROJECT_ROOT} [read_only]",
    ]
    mounts = payload.get("mounts", [])
    if isinstance(mounts, list):
        for mount in mounts:
            if not isinstance(mount, dict):
                continue
            name = str(mount.get("name", "") or "").strip()
            host_path = str(mount.get("host_path", "") or "").strip()
            container_path = str(mount.get("container_path", "") or "").strip()
            permission = str(mount.get("permission", "") or "").strip()
            write_scope = str(mount.get("write_scope", "") or "").strip()
            if name == "workspace_copy":
                continue
            suffix = f"; write_scope={write_scope}" if write_scope else ""
            lines.append(
                f"- {name}: {host_path} -> {container_path} [{permission}{suffix}]"
            )
    ephemeral_paths = payload.get("ephemeral_paths", [])
    if isinstance(ephemeral_paths, list) and ephemeral_paths:
        lines.append(
            "- ephemeral_paths: " + ", ".join(str(item) for item in ephemeral_paths)
        )
    return "\n".join(lines)
