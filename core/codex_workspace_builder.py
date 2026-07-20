from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json
from core.codex_run_layout import (
    build_codex_executor_workspace_copy_dir,
    build_codex_reviewer_workspace_copy_dir,
    build_codex_stage_executor_workspace_copy_dir,
    build_codex_stage_reviewer_workspace_copy_dir,
    build_codex_workspace_manifest_path,
    ensure_codex_run_layout,
)
from core.codex_workspace_policy import (
    build_workspace_copy_policy,
    normalize_codex_workspace_role,
    should_copy_workspace_relative_path_for_role,
    should_exclude_workspace_copy_name,
    should_exclude_workspace_copy_relative_path,
)


def _resolve_project_root(project_root: Any | None = None) -> Path:
    if project_root is None:
        return Path(__file__).resolve().parents[1]
    return Path(project_root).resolve()


def _build_workspace_copy_dir(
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


def _ignore_workspace_copy_entries(
    directory: str,
    names: list[str],
    *,
    project_root: Path,
) -> set[str]:
    resolved_directory = Path(directory).resolve()
    ignored: set[str] = set()
    for name in names:
        if should_exclude_workspace_copy_name(name):
            ignored.add(name)
            continue
        candidate_path = (resolved_directory / name).resolve()
        try:
            relative_path = candidate_path.relative_to(project_root)
        except ValueError:
            continue
        if should_exclude_workspace_copy_relative_path(relative_path):
            ignored.add(name)
    return ignored


def _ensure_bind_mount_placeholder_dirs(
    workspace_copy_dir: Path,
    *,
    placeholder_dirs: list[str] | tuple[str, ...],
) -> list[str]:
    created_paths: list[str] = []
    for relative_path in placeholder_dirs:
        normalized_relative_path = str(relative_path or "").strip().replace("\\", "/").strip("/")
        if not normalized_relative_path:
            continue
        target_dir = workspace_copy_dir / normalized_relative_path
        target_dir.mkdir(parents=True, exist_ok=True)
        created_paths.append(normalized_relative_path)
    return created_paths


def build_workspace_copy_manifest(
    *,
    run_id: Any,
    role: Any = "executor",
    stage_name: Any | None = None,
    project_root: Any | None = None,
    executor_session_index: int = 1,
    executor_attempt_index: int = 1,
    reviewer_round_index: int = 1,
) -> dict[str, Any]:
    normalized_role = normalize_codex_workspace_role(role)
    resolved_project_root = _resolve_project_root(project_root)
    policy = build_workspace_copy_policy(
        mode=normalized_role,
        project_root=resolved_project_root,
    )
    workspace_copy_dir = _build_workspace_copy_dir(
        run_id,
        role=normalized_role,
        stage_name=stage_name,
        project_root=resolved_project_root,
        executor_session_index=executor_session_index,
        reviewer_round_index=reviewer_round_index,
    )

    copied_sources: list[str] = []
    missing_sources: list[str] = []
    for relative_path in policy["repo_relative_include_paths"]:
        source_path = resolved_project_root / relative_path
        if source_path.exists():
            copied_sources.append(relative_path)
        else:
            missing_sources.append(relative_path)

    return {
        "schema_version": "codex_workspace_manifest_v1",
        "run_id": str(run_id or "").strip() or "unknown_run",
        "role": normalized_role,
        "project_root": str(resolved_project_root),
        "workspace_copy_dir": str(workspace_copy_dir),
        "workspace_copy_read_only_intent": bool(
            policy.get("workspace_copy_read_only_intent", True)
        ),
        "executor_session_index": int(executor_session_index or 1)
        if normalized_role == "executor"
        else 0,
        "executor_attempt_index": int(executor_attempt_index or 1)
        if normalized_role == "executor"
        else 0,
        "stage_name": str(stage_name or "").strip(),
        "copied_sources": copied_sources,
        "missing_sources": missing_sources,
        "excluded_top_level_paths": list(policy["excluded_top_level_paths"]),
        "excluded_names": list(policy["excluded_names"]),
        "excluded_prefixes": list(policy["excluded_prefixes"]),
        "excluded_suffixes": list(policy["excluded_suffixes"]),
        "bind_mount_placeholder_dirs": list(
            policy.get("bind_mount_placeholder_dirs", [])
        ),
        "container_paths": dict(policy["container_paths"]),
    }


def build_workspace_copy(
    *,
    run_id: Any,
    role: Any = "executor",
    stage_name: Any | None = None,
    project_root: Any | None = None,
    executor_session_index: int = 1,
    executor_attempt_index: int = 1,
    reviewer_round_index: int = 1,
    preserve_existing: bool = False,
) -> dict[str, Any]:
    normalized_role = normalize_codex_workspace_role(role)
    resolved_project_root = _resolve_project_root(project_root)
    workspace_copy_dir = _build_workspace_copy_dir(
        run_id,
        role=normalized_role,
        stage_name=stage_name,
        project_root=resolved_project_root,
        executor_session_index=executor_session_index,
        reviewer_round_index=reviewer_round_index,
    )
    ensure_kwargs: dict[str, Any] = {
        "project_root": resolved_project_root,
    }
    if normalized_role == "reviewer":
        ensure_kwargs["reviewer_round_index"] = reviewer_round_index
    else:
        ensure_kwargs["executor_session_index"] = executor_session_index
        ensure_kwargs["executor_attempt_index"] = executor_attempt_index
    if str(stage_name or "").strip():
        ensure_kwargs["stage_name"] = stage_name
    ensure_codex_run_layout(run_id, **ensure_kwargs)

    if workspace_copy_dir.exists() and not preserve_existing:
        shutil.rmtree(workspace_copy_dir)
    workspace_copy_dir.mkdir(parents=True, exist_ok=True)

    policy = build_workspace_copy_policy(
        mode=normalized_role,
        project_root=resolved_project_root,
    )
    copied_sources: list[str] = []
    missing_sources: list[str] = []
    for relative_path in policy["repo_relative_include_paths"]:
        source_path = resolved_project_root / relative_path
        destination_path = workspace_copy_dir / relative_path
        if not source_path.exists():
            missing_sources.append(relative_path)
            continue
        if not should_copy_workspace_relative_path_for_role(
            relative_path,
            role=normalized_role,
            project_root=resolved_project_root,
        ):
            continue
        copied_sources.append(relative_path)
        if source_path.is_dir():
            shutil.copytree(
                source_path,
                destination_path,
                dirs_exist_ok=True,
                ignore=lambda directory, names: _ignore_workspace_copy_entries(
                    directory,
                    names,
                    project_root=resolved_project_root,
                ),
            )
        else:
            destination_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_path, destination_path)

    created_placeholder_dirs = _ensure_bind_mount_placeholder_dirs(
        workspace_copy_dir,
        placeholder_dirs=tuple(policy.get("bind_mount_placeholder_dirs", ())),
    )

    manifest = build_workspace_copy_manifest(
        run_id=run_id,
        role=normalized_role,
        stage_name=stage_name,
        project_root=resolved_project_root,
        executor_session_index=executor_session_index,
        executor_attempt_index=executor_attempt_index,
        reviewer_round_index=reviewer_round_index,
    )
    manifest["copied_sources"] = copied_sources
    manifest["missing_sources"] = missing_sources
    manifest["created_placeholder_dirs"] = created_placeholder_dirs
    manifest_path = build_codex_workspace_manifest_path(
        run_id,
        project_root=resolved_project_root,
    )
    atomic_write_json(
        manifest_path,
        manifest,
        ensure_ascii=False,
        indent=2,
    )
    manifest["workspace_manifest_path"] = str(manifest_path)
    return manifest
