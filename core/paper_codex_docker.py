from __future__ import annotations

import hashlib
import json
import os
import shutil
import re
import stat
import uuid
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json, atomic_write_text
from core.codex_cli_runner import CodexCliRunner
from core.codex_docker_runner import CodexDockerRunner
from core.settings import Config, ExperimentConfig


CONTAINER_PROJECT_ROOT = "/workspace/project"
CONTAINER_CODEX_ENTRYPOINT = "/usr/local/bin/codex"
PAPER_CODEX_SESSION_SCHEMA_VERSION = "paper_codex_writer_session_v1"
PAPER_CODEX_DOCKER_API_KEY_ENV = "OPENAI_API_KEY_FOR_DOCKER"
_PATH_LIST_KEYS = {"forbidden_inputs", "inspected_artifacts", "updated_files"}
SANITIZED_PACKAGE_DIRNAME = "package"


def host_path_to_container_path(
    path: Any,
    *,
    project_root: Any,
) -> str:
    return CodexDockerRunner.host_path_to_container_path(
        path,
        project_root=project_root,
    )


def rewrite_project_payload_paths_for_container(
    value: Any,
    *,
    project_root: Any,
    key: str = "",
    parent_key: str = "",
) -> Any:
    if isinstance(value, dict):
        return {
            item_key: rewrite_project_payload_paths_for_container(
                item_value,
                project_root=project_root,
                key=str(item_key or ""),
                parent_key=str(key or ""),
            )
            for item_key, item_value in value.items()
        }
    if isinstance(value, list):
        if _is_path_collection_key(key=key, parent_key=parent_key):
            return [
                _rewrite_project_string_path(item, project_root=project_root)
                if isinstance(item, str)
                else item
                for item in value
            ]
        return [
            rewrite_project_payload_paths_for_container(
                item,
                project_root=project_root,
                key="",
                parent_key=str(key or ""),
            )
            for item in value
        ]
    if isinstance(value, str) and _is_path_value_key(key=key, parent_key=parent_key):
        return _rewrite_project_string_path(value, project_root=project_root)
    return value


def rewrite_project_payload_paths_for_host_root(
    value: Any,
    *,
    source_root: Any,
    destination_root: Any,
    key: str = "",
    parent_key: str = "",
) -> Any:
    if isinstance(value, dict):
        return {
            item_key: rewrite_project_payload_paths_for_host_root(
                item_value,
                source_root=source_root,
                destination_root=destination_root,
                key=str(item_key or ""),
                parent_key=str(key or ""),
            )
            for item_key, item_value in value.items()
        }
    if isinstance(value, list):
        if _is_path_collection_key(key=key, parent_key=parent_key):
            return [
                _rewrite_project_string_path_for_host_root(
                    item,
                    source_root=source_root,
                    destination_root=destination_root,
                )
                if isinstance(item, str)
                else item
                for item in value
            ]
        return [
            rewrite_project_payload_paths_for_host_root(
                item,
                source_root=source_root,
                destination_root=destination_root,
                key="",
                parent_key=str(key or ""),
            )
            for item in value
        ]
    if isinstance(value, str) and _is_path_value_key(key=key, parent_key=parent_key):
        return _rewrite_project_string_path_for_host_root(
            value,
            source_root=source_root,
            destination_root=destination_root,
        )
    return value


def _make_path_writable(path: Any) -> None:
    try:
        resolved_path = Path(path)
    except Exception:
        return
    try:
        current_mode = resolved_path.stat().st_mode
    except OSError:
        return
    try:
        os.chmod(resolved_path, current_mode | stat.S_IWRITE)
    except OSError:
        return


def _remove_file_with_retry(path: Any) -> None:
    resolved_path = Path(path).resolve()
    if not resolved_path.exists():
        return
    _make_path_writable(resolved_path)
    _make_path_writable(resolved_path.parent)
    try:
        resolved_path.unlink()
    except FileNotFoundError:
        return


def _rmtree_onerror(func, path, exc_info) -> None:
    del exc_info
    _make_path_writable(path)
    _make_path_writable(Path(path).parent)
    func(path)


def _quarantine_existing_path(path: Path) -> Path:
    return path.with_name(f"{path.name}.stale.{uuid.uuid4().hex}")


def _fallback_workspace_path(path: Path) -> Path:
    return path.with_name(f"{path.name}.fallback.{uuid.uuid4().hex}")


def _remove_tree_with_retry(path: Any) -> None:
    resolved_path = Path(path).resolve()
    if not resolved_path.exists():
        return
    try:
        shutil.rmtree(resolved_path, onerror=_rmtree_onerror)
        return
    except FileNotFoundError:
        return
    except OSError as exc:
        quarantine_path = _quarantine_existing_path(resolved_path)
        os.replace(resolved_path, quarantine_path)
        try:
            shutil.rmtree(quarantine_path, onerror=_rmtree_onerror)
        except OSError:
            # The original workspace path is now free for reuse. Leave stale cleanup
            # as best-effort so transient Windows locks do not block the route.
            pass
        return


def _prepare_workspace_root_for_copy(
    path: Any,
    *,
    preserve_existing_root: bool,
) -> dict[str, Any]:
    requested_workspace_root = Path(path).resolve()
    if preserve_existing_root:
        return {
            "workspace_root": requested_workspace_root,
            "requested_workspace_root": requested_workspace_root,
            "workspace_root_cleanup_status": (
                "preserved_existing_root"
                if requested_workspace_root.exists()
                else "not_needed"
            ),
            "workspace_root_cleanup_error": "",
        }
    if not requested_workspace_root.exists():
        return {
            "workspace_root": requested_workspace_root,
            "requested_workspace_root": requested_workspace_root,
            "workspace_root_cleanup_status": "not_needed",
            "workspace_root_cleanup_error": "",
        }
    try:
        _remove_tree_with_retry(requested_workspace_root)
        return {
            "workspace_root": requested_workspace_root,
            "requested_workspace_root": requested_workspace_root,
            "workspace_root_cleanup_status": "cleared_existing_root",
            "workspace_root_cleanup_error": "",
        }
    except OSError as exc:
        fallback_workspace_root = _fallback_workspace_path(
            requested_workspace_root
        ).resolve()
        if fallback_workspace_root.exists():
            _remove_tree_with_retry(fallback_workspace_root)
        return {
            "workspace_root": fallback_workspace_root,
            "requested_workspace_root": requested_workspace_root,
            "workspace_root_cleanup_status": "fallback_root_after_cleanup_failed",
            "workspace_root_cleanup_error": f"{type(exc).__name__}: {exc}",
        }


def _remove_existing_path(path: Any) -> None:
    resolved_path = Path(path).resolve()
    if not resolved_path.exists():
        return
    if resolved_path.is_dir():
        _remove_tree_with_retry(resolved_path)
        return
    _remove_file_with_retry(resolved_path)


def build_paper_codex_workspace_layout(
    *,
    route_dir: Any,
    role: Any,
) -> dict[str, str]:
    normalized_role = str(role or "").strip().lower() or "writer"
    workspace_root = Path(route_dir).resolve() / f"{normalized_role}_workspace"
    workspace_package_dir = workspace_root / SANITIZED_PACKAGE_DIRNAME
    return {
        "role": normalized_role,
        "workspace_root": str(workspace_root),
        "workspace_package_dir": str(workspace_package_dir),
        "workspace_resources_dir": str(workspace_root / "resources"),
        "workspace_codex_skills_dir": str(workspace_root / "codex_skills"),
        "workspace_manifest_path": str(workspace_root / "workspace_manifest.json"),
    }


def apply_paper_codex_workspace_manifest_paths(
    workspace_paths: dict[str, Any],
    workspace_manifest: dict[str, Any],
) -> dict[str, Any]:
    result = dict(workspace_paths)
    requested_workspace_root = Path(
        str(
            workspace_manifest.get("requested_workspace_root")
            or result.get("workspace_root")
            or ""
        )
    ).resolve()
    workspace_root = Path(
        str(workspace_manifest.get("workspace_root") or requested_workspace_root)
    ).resolve()
    workspace_package_dir = Path(
        str(
            workspace_manifest.get("workspace_package_dir")
            or workspace_root / SANITIZED_PACKAGE_DIRNAME
        )
    ).resolve()
    workspace_manifest_path = Path(
        str(
            workspace_manifest.get("workspace_manifest_path")
            or workspace_root / "workspace_manifest.json"
        )
    ).resolve()

    def _rebase_path_value(value: Any) -> Any:
        if not isinstance(value, Path):
            return value
        resolved_value = value.resolve()
        try:
            relative_value = resolved_value.relative_to(requested_workspace_root)
        except ValueError:
            return value
        return (workspace_root / relative_value).resolve()

    for key, value in list(result.items()):
        result[key] = _rebase_path_value(value)
    result["workspace_root"] = workspace_root
    result["workspace_package_dir"] = workspace_package_dir
    result["workspace_manifest_path"] = workspace_manifest_path
    return result


def build_paper_codex_workspace_copy(
    *,
    workspace_root: Any,
    project_dir: Any,
    project_relative_paths: list[Any] | tuple[Any, ...],
    repo_root: Any,
    repo_relative_paths: list[Any] | tuple[Any, ...],
    project_placeholder_dirs: list[Any] | tuple[Any, ...] | None = None,
    role: Any = "",
    preserve_existing_root: bool = False,
) -> dict[str, Any]:
    cleanup_result = _prepare_workspace_root_for_copy(
        workspace_root,
        preserve_existing_root=preserve_existing_root,
    )
    resolved_workspace_root = Path(cleanup_result["workspace_root"]).resolve()
    resolved_project_dir = Path(project_dir).resolve()
    resolved_repo_root = Path(repo_root).resolve()
    workspace_package_dir = resolved_workspace_root / SANITIZED_PACKAGE_DIRNAME
    manifest_path = resolved_workspace_root / "workspace_manifest.json"

    workspace_package_dir.mkdir(parents=True, exist_ok=True)

    copied_project_relative_paths: list[str] = []
    copied_repo_relative_paths: list[str] = []
    missing_project_relative_paths: list[str] = []
    missing_repo_relative_paths: list[str] = []
    created_project_dirs: list[str] = []

    for relative_path in project_relative_paths:
        normalized_relative_path = _normalize_relative_copy_path(relative_path)
        if not normalized_relative_path:
            continue
        if _copy_relative_path(
            source_root=resolved_project_dir,
            destination_root=workspace_package_dir,
            relative_path=normalized_relative_path,
            preserve_existing_root=preserve_existing_root,
        ):
            copied_project_relative_paths.append(normalized_relative_path)
        else:
            missing_project_relative_paths.append(normalized_relative_path)

    for relative_path in repo_relative_paths:
        normalized_relative_path = _normalize_relative_copy_path(relative_path)
        if not normalized_relative_path:
            continue
        if _copy_relative_path(
            source_root=resolved_repo_root,
            destination_root=resolved_workspace_root,
            relative_path=normalized_relative_path,
            preserve_existing_root=preserve_existing_root,
        ):
            copied_repo_relative_paths.append(normalized_relative_path)
        else:
            missing_repo_relative_paths.append(normalized_relative_path)

    for relative_dir in project_placeholder_dirs or []:
        normalized_relative_dir = _normalize_relative_copy_path(relative_dir)
        if not normalized_relative_dir:
            continue
        target_dir = workspace_package_dir / normalized_relative_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        created_project_dirs.append(normalized_relative_dir)

    visible_root_entries: list[str] = []
    for relative_path in (
        [SANITIZED_PACKAGE_DIRNAME]
        + copied_repo_relative_paths
        + missing_repo_relative_paths
    ):
        normalized_relative_path = _normalize_relative_copy_path(relative_path)
        if not normalized_relative_path:
            continue
        top_level_name = normalized_relative_path.split("/", 1)[0]
        if top_level_name and top_level_name not in visible_root_entries:
            visible_root_entries.append(top_level_name)

    manifest = {
        "schema_version": "paper_codex_workspace_manifest_v1",
        "role": str(role or "").strip().lower() or "writer",
        "workspace_root": str(resolved_workspace_root),
        "requested_workspace_root": str(cleanup_result["requested_workspace_root"]),
        "workspace_root_cleanup_status": cleanup_result[
            "workspace_root_cleanup_status"
        ],
        "workspace_root_cleanup_error": cleanup_result[
            "workspace_root_cleanup_error"
        ],
        "workspace_package_dir": str(workspace_package_dir),
        "source_project_dir": str(resolved_project_dir),
        "source_repo_root": str(resolved_repo_root),
        "visible_root_entries": visible_root_entries,
        "copied_project_relative_paths": copied_project_relative_paths,
        "copied_repo_relative_paths": copied_repo_relative_paths,
        "missing_project_relative_paths": missing_project_relative_paths,
        "missing_repo_relative_paths": missing_repo_relative_paths,
        "created_project_dirs": created_project_dirs,
    }
    atomic_write_json(
        manifest_path,
        manifest,
        ensure_ascii=False,
        indent=2,
    )
    manifest["workspace_manifest_path"] = str(manifest_path)
    return manifest


def rewrite_json_file_paths_in_place(
    path: Any,
    *,
    source_root: Any,
    destination_root: Any,
) -> bool:
    resolved_path = Path(path).resolve()
    if not resolved_path.exists() or not resolved_path.is_file():
        return False
    try:
        payload = json.loads(resolved_path.read_text(encoding="utf-8"))
    except Exception:
        return False
    if not isinstance(payload, (dict, list)):
        return False
    rewritten_payload = rewrite_project_payload_paths_for_host_root(
        payload,
        source_root=source_root,
        destination_root=destination_root,
    )
    atomic_write_json(
        resolved_path,
        rewritten_payload,
        ensure_ascii=False,
        indent=2,
    )
    return True


def build_project_root_mount_plan(
    *,
    project_root: Any,
    root_permission: str = "writable",
    writable_subpaths: list[Any] | None = None,
) -> dict[str, Any]:
    resolved_project_root = Path(project_root).resolve()
    normalized_root_permission = (
        str(root_permission or "writable").strip().lower() or "writable"
    )
    mounts: list[dict[str, Any]] = [
        {
            "name": "project_root",
            "host_path": str(resolved_project_root),
            "container_path": CONTAINER_PROJECT_ROOT,
            "mode": "bind",
            "permission": (
                "read_only"
                if normalized_root_permission == "read_only"
                else "writable"
            ),
            "write_scope": (
                ""
                if normalized_root_permission == "read_only"
                else CONTAINER_PROJECT_ROOT
            ),
        }
    ]
    for index, writable_subpath in enumerate(writable_subpaths or [], start=1):
        resolved_subpath = Path(writable_subpath).resolve()
        try:
            resolved_subpath.relative_to(resolved_project_root)
        except ValueError as exc:
            raise ValueError(
                f"Writable docker subpath must stay within project_root: {resolved_subpath}"
            ) from exc
        mounts.append(
            {
                "name": f"writable_subpath_{index}",
                "host_path": str(resolved_subpath),
                "container_path": host_path_to_container_path(
                    resolved_subpath,
                    project_root=resolved_project_root,
                ),
                "mode": "bind",
                "permission": "writable",
                "write_scope": host_path_to_container_path(
                    resolved_subpath,
                    project_root=resolved_project_root,
                ),
            }
        )
    return {
        "schema_version": "paper_codex_docker_mount_plan_v1",
        "project_root": str(resolved_project_root),
        "mounts": mounts,
    }


def build_scoped_mount_plan(
    *,
    project_root: Any,
    writable_paths: list[Any] | None = None,
    read_only_paths: list[Any] | None = None,
) -> dict[str, Any]:
    resolved_project_root = Path(project_root).resolve()
    mounts: list[dict[str, Any]] = []
    seen_host_paths: set[str] = set()

    def _append_mount(path: Any, *, permission: str, name_prefix: str) -> None:
        resolved_path = Path(path).resolve()
        resolved_host_path = str(resolved_path)
        if resolved_host_path in seen_host_paths:
            return
        seen_host_paths.add(resolved_host_path)
        container_path = host_path_to_container_path(
            resolved_path,
            project_root=resolved_project_root,
        )
        mounts.append(
            {
                "name": f"{name_prefix}_{len(mounts) + 1}",
                "host_path": resolved_host_path,
                "container_path": container_path,
                "mode": "bind",
                "permission": permission,
                "write_scope": container_path if permission != "read_only" else "",
            }
        )

    for path in read_only_paths or []:
        _append_mount(path, permission="read_only", name_prefix="read_only_path")
    for path in writable_paths or []:
        _append_mount(path, permission="writable", name_prefix="writable_path")

    return {
        "schema_version": "paper_codex_docker_mount_plan_v1",
        "project_root": str(resolved_project_root),
        "mounts": mounts,
    }


def prepare_codex_home(
    *,
    codex_home_dir: Any,
    model_name: Any,
) -> dict[str, Any]:
    resolved_codex_home_dir = Path(codex_home_dir).resolve()
    resolved_codex_home_dir.mkdir(parents=True, exist_ok=True)
    resolved_model_config = Config.resolve_model_config(str(model_name or "").strip() or None)
    docker_api_key = os.getenv(PAPER_CODEX_DOCKER_API_KEY_ENV, "").strip()
    if docker_api_key:
        resolved_model_config = dict(resolved_model_config)
        resolved_model_config["api_key"] = docker_api_key
    atomic_write_text(
        resolved_codex_home_dir / "config.toml",
        _build_run_local_codex_config_toml(resolved_model_config),
        encoding="utf-8",
    )
    atomic_write_json(
        resolved_codex_home_dir / "auth.json",
        _build_run_local_codex_auth_payload(resolved_model_config),
        ensure_ascii=False,
        indent=2,
    )
    return resolved_model_config


def build_paper_codex_session_container_name(
    *,
    project_root: Any,
    role: str = "writer",
) -> str:
    resolved_project_root = Path(project_root).resolve()
    digest = hashlib.sha1(str(resolved_project_root).encode("utf-8")).hexdigest()[:12]
    normalized_role = re.sub(r"[^a-z0-9]+", "-", str(role or "").strip().lower()).strip("-")
    normalized_role = normalized_role or "writer"
    project_token = re.sub(
        r"[^a-z0-9]+",
        "-",
        resolved_project_root.name.lower(),
    ).strip("-")
    project_token = project_token or "paper"
    return f"paper-codex-{normalized_role}-{project_token}-{digest}"


def build_paper_codex_session_status_path(
    *,
    project_root: Any,
    role: str = "writer",
) -> Path:
    resolved_project_root = Path(project_root).resolve()
    return (
        resolved_project_root
        / "codex_route"
        / "reports"
        / f"paper_codex_{str(role or 'writer').strip().lower() or 'writer'}_session.json"
    )


def cleanup_paper_codex_session_container(
    *,
    project_root: Any,
    role: str = "writer",
    container_name: str | None = None,
) -> None:
    resolved_project_root = Path(project_root).resolve()
    session_container_name = str(container_name or "").strip() or build_paper_codex_session_container_name(
        project_root=resolved_project_root,
        role=role,
    )
    if not session_container_name:
        return
    runner = CodexDockerRunner(
        binary_parts=[str(ExperimentConfig.CODEX_DOCKER_BINARY or "docker")]
    )
    runner.cleanup_session_container(container_name=session_container_name)


def resolve_effective_docker_sandbox(requested_sandbox: Any) -> str:
    normalized_requested = (
        str(requested_sandbox or "workspace-write").strip().lower()
        or "workspace-write"
    )
    if normalized_requested == "workspace-write":
        return "danger-full-access"
    return normalized_requested


def run_codex_exec_via_docker(
    *,
    prompt: str,
    project_root: Any,
    working_dir: Any,
    output_schema_path: Any | None,
    final_output_path: Any,
    sandbox: Any,
    model: Any,
    timeout_seconds: int | float,
    startup_timeout_seconds: int | float | None = None,
    image_preflight_timeout_seconds: int | float | None = None,
    stdout_path: Any,
    stderr_path: Any,
    events_output_path: Any,
    codex_home_dir: Any,
    mount_plan: dict[str, Any] | None = None,
    dry_run: bool,
    container_name: str | None = None,
    session_container_name: str | None = None,
    session_status_path: Any | None = None,
    early_success_file_path: Any | None = None,
    early_success_absent_path: Any | None = None,
    early_success_min_bytes: int = 1,
    early_success_quiescence_seconds: int | float = 5.0,
    early_success_poll_seconds: int | float = 1.0,
) -> dict[str, Any]:
    resolved_project_root = Path(project_root).resolve()
    resolved_working_dir = Path(working_dir).resolve()
    resolved_output_schema_path = (
        Path(output_schema_path).resolve()
        if output_schema_path
        else None
    )
    resolved_final_output_path = Path(final_output_path).resolve()
    resolved_stdout_path = Path(stdout_path).resolve() if stdout_path else None
    resolved_stderr_path = Path(stderr_path).resolve() if stderr_path else None
    resolved_events_output_path = (
        Path(events_output_path).resolve() if events_output_path else None
    )
    resolved_early_success_file_path = (
        Path(early_success_file_path).resolve()
        if early_success_file_path
        else None
    )
    resolved_early_success_absent_path = (
        Path(early_success_absent_path).resolve()
        if early_success_absent_path
        else None
    )
    resolved_codex_home_dir = Path(codex_home_dir).resolve()
    resolved_model_config = prepare_codex_home(
        codex_home_dir=resolved_codex_home_dir,
        model_name=model,
    )

    container_working_dir = host_path_to_container_path(
        resolved_working_dir,
        project_root=resolved_project_root,
    )
    container_output_schema_path = (
        host_path_to_container_path(
            resolved_output_schema_path,
            project_root=resolved_project_root,
        )
        if resolved_output_schema_path is not None
        else ""
    )
    container_final_output_path = host_path_to_container_path(
        resolved_final_output_path,
        project_root=resolved_project_root,
    )
    container_codex_home_dir = host_path_to_container_path(
        resolved_codex_home_dir,
        project_root=resolved_project_root,
    )
    effective_sandbox = resolve_effective_docker_sandbox(sandbox)

    cli_runner = CodexCliRunner(binary_parts=["codex"])
    cli_command = cli_runner.build_exec_command(
        working_dir=container_working_dir,
        output_schema_path=container_output_schema_path,
        final_output_path=container_final_output_path,
        sandbox=effective_sandbox,
        ask_for_approval=ExperimentConfig.CODEX_ASK_FOR_APPROVAL,
        model=resolved_model_config.get("model", "") or None,
        emit_json_events=True,
    )
    try:
        exec_index = cli_command.index("exec")
    except ValueError:
        inner_command = list(cli_command)
    else:
        inner_command = list(cli_command[exec_index:])
    session_inner_command = (
        [CONTAINER_CODEX_ENTRYPOINT, *inner_command]
        if inner_command
        else [CONTAINER_CODEX_ENTRYPOINT]
    )

    docker_runner = CodexDockerRunner(
        binary_parts=[str(ExperimentConfig.CODEX_DOCKER_BINARY or "docker")]
    )
    effective_mount_plan = (
        dict(mount_plan)
        if isinstance(mount_plan, dict)
        else build_project_root_mount_plan(project_root=resolved_project_root)
    )
    env_payload = _build_codex_container_env(
        resolved_model_config,
        container_codex_home_path=container_codex_home_dir,
    )
    image_name = str(ExperimentConfig.CODEX_DOCKER_IMAGE or "").strip() or "ai4s-codex-executor:latest"
    image_preflight = {
        "schema_version": "codex_docker_image_preflight_result_v1",
        "command": [],
        "image": image_name,
        "available": None,
        "status": "skipped",
        "exit_code": None,
        "timed_out": False,
        "stdout": "",
        "stderr": "",
    }
    if not dry_run and image_preflight_timeout_seconds is not None:
        image_preflight = docker_runner.inspect_image(
            image=image_name,
            timeout_seconds=image_preflight_timeout_seconds,
        )
    execution_image = str(
        image_preflight.get("resolved_image_reference", "") or image_name
    ).strip() or image_name
    one_shot_container_name = str(container_name or "").strip()
    session_container = str(session_container_name or "").strip()
    if not dry_run and image_preflight.get("available") is False:
        preflight_status = str(image_preflight.get("status", "") or "")
        execution_status = {
            "missing": "image_missing",
            "timeout": "image_preflight_timeout",
        }.get(preflight_status, "image_preflight_unavailable")
        preflight_message = str(
            image_preflight.get("stderr", "")
            or f"Docker image preflight failed for {image_name}."
        ).strip()
        if resolved_stderr_path is not None and preflight_message:
            atomic_write_text(
                resolved_stderr_path,
                preflight_message + "\n",
                encoding="utf-8",
            )
        docker_result = {
            "schema_version": "codex_docker_runner_result_v1",
            "command": list(image_preflight.get("command", [])),
            "image": image_name,
            "container_name": one_shot_container_name or session_container,
            "exit_code": image_preflight.get("exit_code", None),
            "timed_out": bool(image_preflight.get("timed_out", False)),
            "execution_status": execution_status,
            "stdout_path": str(resolved_stdout_path) if resolved_stdout_path else "",
            "stderr_path": str(resolved_stderr_path) if resolved_stderr_path else "",
            "stderr_warnings_path": "",
            "stderr_warning_count": 0,
            "nonfatal_warnings": [],
        }
    elif session_container:
        if dry_run:
            docker_result = {
                "schema_version": "codex_docker_session_result_v1",
                "command": [
                    "docker",
                    "exec",
                    session_container,
                    *session_inner_command,
                ],
                "image": image_name,
                "container_name": session_container,
                "exit_code": None,
                "timed_out": False,
                "execution_status": "dry_run",
                "stdout_path": str(resolved_stdout_path) if resolved_stdout_path else "",
                "stderr_path": str(resolved_stderr_path) if resolved_stderr_path else "",
                "stderr_warnings_path": "",
                "stderr_warning_count": 0,
                "nonfatal_warnings": [],
                "session_container_name": session_container,
                "session_reused": False,
                "session_started": False,
            }
        else:
            session_was_running = docker_runner.is_container_running(
                container_name=session_container
            )
            session_started = False
            if not session_was_running:
                docker_runner.cleanup_session_container(container_name=session_container)
                session_start = docker_runner.start_session_container(
                    image=execution_image,
                    mount_plan=effective_mount_plan,
                    container_name=session_container,
                    workdir=CONTAINER_PROJECT_ROOT,
                    env=env_payload,
                    extra_args=["--entrypoint", "/bin/sh"],
                )
                session_started = bool(session_start.get("execution_status", "") == "started")
            docker_result = docker_runner.run_command_in_session(
                container_name=session_container,
                inner_command=session_inner_command,
                timeout_seconds=max(60.0, float(timeout_seconds)),
                stdin_text=str(prompt or ""),
                stdout_path=resolved_stdout_path,
                stderr_path=resolved_stderr_path,
                preserve_container_on_timeout=True,
            )
            docker_result.update(
                {
                    "schema_version": "codex_docker_session_result_v1",
                    "image": image_name,
                    "session_container_name": session_container,
                    "session_reused": bool(session_was_running),
                    "session_started": bool(session_started),
                }
            )
    else:
        docker_result = docker_runner.run_container(
            image=execution_image,
            mount_plan=effective_mount_plan,
            inner_command=inner_command,
            workdir=CONTAINER_PROJECT_ROOT,
            container_name=one_shot_container_name or None,
            timeout_seconds=max(60.0, float(timeout_seconds)),
            startup_timeout_seconds=startup_timeout_seconds,
            stdin_text=str(prompt or ""),
            stdout_path=resolved_stdout_path,
            stderr_path=resolved_stderr_path,
            env=env_payload,
            extra_args=["--entrypoint", CONTAINER_CODEX_ENTRYPOINT],
            dry_run=bool(dry_run),
            early_success_file_path=resolved_early_success_file_path,
            early_success_absent_path=resolved_early_success_absent_path,
            early_success_min_bytes=early_success_min_bytes,
            early_success_quiescence_seconds=early_success_quiescence_seconds,
            early_success_poll_seconds=early_success_poll_seconds,
        )
    docker_result["image_preflight"] = image_preflight
    docker_result["requested_image"] = image_name
    docker_result["resolved_image_reference"] = execution_image
    if (
        resolved_stdout_path is not None
        and resolved_stdout_path.exists()
        and resolved_events_output_path is not None
    ):
        atomic_write_text(
            resolved_events_output_path,
            resolved_stdout_path.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    result_payload = {
        "docker_result": docker_result,
        "effective_sandbox": effective_sandbox,
        "resolved_model_config": {
            "alias": str(resolved_model_config.get("alias", "") or "").strip(),
            "provider": str(resolved_model_config.get("provider", "") or "").strip(),
            "model": str(resolved_model_config.get("model", "") or "").strip(),
            "base_url": str(resolved_model_config.get("base_url", "") or "").strip(),
            "reasoning_effort": str(
                resolved_model_config.get("reasoning_effort", "") or ""
            ).strip(),
        },
        "container_working_dir": container_working_dir,
        "container_output_schema_path": container_output_schema_path,
        "container_final_output_path": container_final_output_path,
        "container_codex_home_dir": container_codex_home_dir,
        "early_success_file_path": str(resolved_early_success_file_path)
        if resolved_early_success_file_path is not None
        else "",
        "early_success_absent_path": str(resolved_early_success_absent_path)
        if resolved_early_success_absent_path is not None
        else "",
        "container_name": str(
            docker_result.get("container_name", one_shot_container_name) or ""
        ).strip(),
        "mount_plan": effective_mount_plan,
    }
    if session_container:
        session_path = Path(
            session_status_path
            if session_status_path is not None
            else build_paper_codex_session_status_path(
                project_root=resolved_project_root,
                role="writer",
            )
        ).resolve()
        existing_session_payload: dict[str, Any] = {}
        if session_path.exists():
            try:
                existing_payload = json.loads(session_path.read_text(encoding="utf-8"))
            except Exception:
                existing_payload = {}
            if isinstance(existing_payload, dict):
                existing_session_payload = existing_payload
        session_payload = {
            "schema_version": PAPER_CODEX_SESSION_SCHEMA_VERSION,
            "role": str(
                existing_session_payload.get("role", "") or "writer"
            ).strip()
            or "writer",
            "project_root": str(resolved_project_root),
            "container_name": session_container,
            "session_status_path": str(session_path),
            "session_reused": bool(docker_result.get("session_reused", False)),
            "session_started": bool(docker_result.get("session_started", False)),
            "container_running": bool(docker_runner.is_container_running(container_name=session_container)),
            "execution_status": str(docker_result.get("execution_status", "") or "").strip(),
            "execution_mode": str(
                existing_session_payload.get("execution_mode", "") or ""
            ).strip(),
            "debug_mode_enabled": bool(
                existing_session_payload.get("debug_mode_enabled", False)
            ),
            "cleanup_requested": bool(
                existing_session_payload.get("cleanup_requested", False)
            ),
            "cleanup_attempted": bool(
                existing_session_payload.get("cleanup_attempted", False)
            ),
            "cleanup_completed": bool(
                existing_session_payload.get("cleanup_completed", False)
            ),
            "cleanup_skipped_due_to_debug": bool(
                existing_session_payload.get("cleanup_skipped_due_to_debug", False)
            ),
            "cleanup_decision": str(
                existing_session_payload.get("cleanup_decision", "") or ""
            ).strip(),
            "cleanup_reason": str(
                existing_session_payload.get("cleanup_reason", "") or ""
            ).strip(),
            "writer_failure_detected": bool(
                existing_session_payload.get("writer_failure_detected", False)
            ),
            "writer_failure_reason": str(
                existing_session_payload.get("writer_failure_reason", "") or ""
            ).strip(),
            "session_container_preserved_on_timeout": bool(
                docker_result.get("session_container_preserved_on_timeout", False)
            ),
        }
        session_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(
            session_path,
            session_payload,
            ensure_ascii=False,
            indent=2,
        )
        result_payload["session_container_name"] = session_container
        result_payload["session_status_path"] = str(session_path)
        result_payload["session_payload"] = session_payload
    return result_payload


def _rewrite_project_string_path(value: str, *, project_root: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return text
    try:
        candidate = Path(text).resolve()
    except (OSError, RuntimeError):
        return text
    resolved_project_root = Path(project_root).resolve()
    try:
        candidate.relative_to(resolved_project_root)
    except ValueError:
        return text
    return host_path_to_container_path(candidate, project_root=resolved_project_root)


def _rewrite_project_string_path_for_host_root(
    value: str,
    *,
    source_root: Any,
    destination_root: Any,
) -> str:
    text = str(value or "").strip()
    if not text:
        return text
    normalized_value = text.replace("\\", "/").rstrip("/")
    normalized_source_root = str(source_root or "").strip().replace("\\", "/").rstrip("/")
    if not normalized_source_root:
        return text
    if normalized_value == normalized_source_root:
        relative_suffix = ""
    elif normalized_value.startswith(normalized_source_root + "/"):
        relative_suffix = normalized_value[len(normalized_source_root) + 1 :]
    else:
        return text
    resolved_destination_root = Path(destination_root).resolve()
    if not relative_suffix:
        return str(resolved_destination_root)
    return str((resolved_destination_root / Path(relative_suffix)).resolve())


def _normalize_relative_copy_path(relative_path: Any) -> str:
    return str(relative_path or "").strip().replace("\\", "/").strip("/")


def _copy_relative_path(
    *,
    source_root: Path,
    destination_root: Path,
    relative_path: str,
    preserve_existing_root: bool = False,
) -> bool:
    source_path = (source_root / relative_path).resolve()
    if not source_path.exists():
        return False
    destination_path = destination_root / relative_path
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    if preserve_existing_root and destination_path.exists():
        if destination_path.is_dir():
            for child in list(destination_path.iterdir()):
                try:
                    _remove_existing_path(child)
                except OSError:
                    continue
        else:
            try:
                _remove_existing_path(destination_path)
            except OSError:
                pass
    if source_path.is_dir():
        shutil.copytree(
            source_path,
            destination_path,
            dirs_exist_ok=True,
        )
    else:
        shutil.copy2(source_path, destination_path)
    return True


def _is_path_value_key(*, key: str, parent_key: str) -> bool:
    normalized_key = str(key or "").strip().lower()
    normalized_parent_key = str(parent_key or "").strip().lower()
    if normalized_parent_key == "section_input_paths":
        return True
    if normalized_key == "project_dir":
        return True
    return normalized_key.endswith(("_path", "_dir"))


def _is_path_collection_key(*, key: str, parent_key: str) -> bool:
    normalized_key = str(key or "").strip().lower()
    normalized_parent_key = str(parent_key or "").strip().lower()
    if normalized_parent_key == "section_input_paths":
        return True
    if normalized_key in _PATH_LIST_KEYS:
        return True
    return normalized_key.endswith("_paths")


def _build_codex_container_env(
    resolved_model_config: dict[str, Any],
    *,
    container_codex_home_path: str = "",
) -> dict[str, str]:
    payload = (
        resolved_model_config if isinstance(resolved_model_config, dict) else {}
    )
    env: dict[str, str] = {}
    api_key = str(payload.get("api_key", "") or "").strip()
    base_url = str(payload.get("base_url", "") or "").strip()
    if api_key:
        env["OPENAI_API_KEY"] = api_key
    if base_url:
        env["OPENAI_BASE_URL"] = base_url
    if str(container_codex_home_path or "").strip():
        env["CODEX_HOME"] = str(container_codex_home_path).strip()
    return env


def _build_run_local_codex_config_toml(
    resolved_model_config: dict[str, Any],
) -> str:
    payload = (
        resolved_model_config if isinstance(resolved_model_config, dict) else {}
    )
    model_name = str(payload.get("model", "") or "").strip() or "gpt-5.4"
    base_url = (
        str(payload.get("base_url", "") or "").strip()
        or "https://api.openai.com/v1"
    )
    reasoning_effort = str(payload.get("reasoning_effort", "") or "").strip()
    lines = [
        'model_provider = "project_provider"',
        f'model = "{model_name}"',
        'disable_response_storage = true',
        "",
        "[model_providers.project_provider]",
        'name = "project_provider"',
        f'base_url = "{base_url}"',
        'wire_api = "responses"',
        "requires_openai_auth = true",
    ]
    if reasoning_effort:
        lines.insert(2, f'model_reasoning_effort = "{reasoning_effort}"')
    return "\n".join(lines) + "\n"


def _build_run_local_codex_auth_payload(
    resolved_model_config: dict[str, Any],
) -> dict[str, str]:
    payload = (
        resolved_model_config if isinstance(resolved_model_config, dict) else {}
    )
    api_key = str(payload.get("api_key", "") or "").strip()
    if not api_key:
        return {}
    return {"OPENAI_API_KEY": api_key}
