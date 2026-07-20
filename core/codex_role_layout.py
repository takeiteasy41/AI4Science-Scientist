from __future__ import annotations

from pathlib import Path
from typing import Any

from core.codex_run_layout import (
    build_codex_executor_attempt_dir,
    build_codex_executor_session_dir,
    build_codex_executor_workspace_copy_dir,
    build_codex_reviewer_round_dir,
    build_codex_reviewer_workspace_copy_dir,
    build_codex_stage_executor_attempt_dir,
    build_codex_stage_executor_workspace_copy_dir,
    build_codex_stage_reviewer_review_dir,
    build_codex_stage_reviewer_workspace_copy_dir,
    ensure_codex_run_layout,
)
from core.codex_workspace_policy import normalize_codex_workspace_role


def _resolve_project_root(project_root: Any | None = None) -> Path:
    if project_root is None:
        return Path(__file__).resolve().parents[1]
    return Path(project_root).resolve()


def build_executor_codex_home_dir(
    run_id: Any,
    session_index: Any,
    *,
    stage_name: Any | None = None,
    project_root: Any | None = None,
) -> Path:
    if str(stage_name or "").strip():
        return (
            build_codex_stage_executor_workspace_copy_dir(
                run_id,
                stage_name,
                project_root=project_root,
            ).parent
            / "codex_home"
        )
    return (
        build_codex_executor_session_dir(
            run_id,
            session_index,
            project_root=project_root,
        )
        / "codex_home"
    )


def build_reviewer_codex_home_dir(
    run_id: Any,
    round_index: Any,
    *,
    stage_name: Any | None = None,
    project_root: Any | None = None,
) -> Path:
    if str(stage_name or "").strip():
        return (
            build_codex_stage_reviewer_review_dir(
                run_id,
                stage_name,
                round_index,
                project_root=project_root,
            )
            / "codex_home"
        )
    return (
        build_codex_reviewer_round_dir(
            run_id,
            round_index,
            project_root=project_root,
        )
        / "codex_home"
    )


def build_executor_logs_dir(
    run_id: Any,
    session_index: Any,
    *,
    executor_attempt_index: Any = 1,
    stage_name: Any | None = None,
    project_root: Any | None = None,
) -> Path:
    if str(stage_name or "").strip():
        return (
            build_codex_stage_executor_attempt_dir(
                run_id,
                stage_name,
                executor_attempt_index,
                project_root=project_root,
            )
            / "logs"
        )
    return (
        build_codex_executor_attempt_dir(
            run_id,
            session_index,
            executor_attempt_index,
            project_root=project_root,
        )
        / "logs"
    )


def build_reviewer_logs_dir(
    run_id: Any,
    round_index: Any,
    *,
    stage_name: Any | None = None,
    project_root: Any | None = None,
) -> Path:
    if str(stage_name or "").strip():
        return (
            build_codex_stage_reviewer_review_dir(
                run_id,
                stage_name,
                round_index,
                project_root=project_root,
            )
            / "logs"
        )
    return (
        build_codex_reviewer_round_dir(
            run_id,
            round_index,
            project_root=project_root,
        )
        / "logs"
    )


def build_executor_output_dir(
    run_id: Any,
    session_index: Any,
    *,
    executor_attempt_index: Any = 1,
    stage_name: Any | None = None,
    project_root: Any | None = None,
) -> Path:
    if str(stage_name or "").strip():
        return (
            build_codex_stage_executor_attempt_dir(
                run_id,
                stage_name,
                executor_attempt_index,
                project_root=project_root,
            )
            / "output"
        )
    return (
        build_codex_executor_attempt_dir(
            run_id,
            session_index,
            executor_attempt_index,
            project_root=project_root,
        )
        / "output"
    )


def build_reviewer_output_dir(
    run_id: Any,
    round_index: Any,
    *,
    stage_name: Any | None = None,
    project_root: Any | None = None,
) -> Path:
    if str(stage_name or "").strip():
        return (
            build_codex_stage_reviewer_review_dir(
                run_id,
                stage_name,
                round_index,
                project_root=project_root,
            )
            / "output"
        )
    return (
        build_codex_reviewer_round_dir(
            run_id,
            round_index,
            project_root=project_root,
        )
        / "output"
    )


def build_executor_skill_instance_dir(
    run_id: Any,
    session_index: Any,
    *,
    stage_name: Any | None = None,
    project_root: Any | None = None,
) -> Path:
    return build_executor_codex_home_dir(
        run_id,
        session_index,
        stage_name=stage_name,
        project_root=project_root,
    ) / "skills"


def build_reviewer_skill_instance_dir(
    run_id: Any,
    round_index: Any,
    *,
    stage_name: Any | None = None,
    project_root: Any | None = None,
) -> Path:
    return build_reviewer_codex_home_dir(
        run_id,
        round_index,
        stage_name=stage_name,
        project_root=project_root,
    ) / "skills"


def build_codex_role_layout(
    *,
    run_id: Any,
    role: Any,
    stage_name: Any | None = None,
    project_root: Any | None = None,
    executor_session_index: int = 1,
    executor_attempt_index: int = 1,
    reviewer_round_index: int = 1,
) -> dict[str, str]:
    normalized_role = normalize_codex_workspace_role(role)
    resolved_project_root = _resolve_project_root(project_root)
    normalized_stage_name = str(stage_name or "").strip()
    if normalized_role == "reviewer":
        if normalized_stage_name:
            root_dir = build_codex_stage_reviewer_review_dir(
                run_id,
                normalized_stage_name,
                reviewer_round_index,
                project_root=resolved_project_root,
            )
            workspace_copy_dir = build_codex_stage_reviewer_workspace_copy_dir(
                run_id,
                normalized_stage_name,
                reviewer_round_index,
                project_root=resolved_project_root,
            )
        else:
            root_dir = build_codex_reviewer_round_dir(
                run_id,
                reviewer_round_index,
                project_root=resolved_project_root,
            )
            workspace_copy_dir = build_codex_reviewer_workspace_copy_dir(
                run_id,
                reviewer_round_index,
                project_root=resolved_project_root,
            )
        codex_home_dir = build_reviewer_codex_home_dir(
            run_id,
            reviewer_round_index,
            stage_name=normalized_stage_name,
            project_root=resolved_project_root,
        )
        logs_dir = build_reviewer_logs_dir(
            run_id,
            reviewer_round_index,
            stage_name=normalized_stage_name,
            project_root=resolved_project_root,
        )
        output_dir = build_reviewer_output_dir(
            run_id,
            reviewer_round_index,
            stage_name=normalized_stage_name,
            project_root=resolved_project_root,
        )
        skill_instance_dir = build_reviewer_skill_instance_dir(
            run_id,
            reviewer_round_index,
            stage_name=normalized_stage_name,
            project_root=resolved_project_root,
        )
        session_root_dir = root_dir
        attempt_root_dir = root_dir
    else:
        if normalized_stage_name:
            session_root_dir = build_codex_stage_executor_workspace_copy_dir(
                run_id,
                normalized_stage_name,
                project_root=resolved_project_root,
            ).parent
            attempt_root_dir = build_codex_stage_executor_attempt_dir(
                run_id,
                normalized_stage_name,
                executor_attempt_index,
                project_root=resolved_project_root,
            )
        else:
            session_root_dir = build_codex_executor_session_dir(
                run_id,
                executor_session_index,
                project_root=resolved_project_root,
            )
            attempt_root_dir = build_codex_executor_attempt_dir(
                run_id,
                executor_session_index,
                executor_attempt_index,
                project_root=resolved_project_root,
            )
        root_dir = attempt_root_dir
        if normalized_stage_name:
            workspace_copy_dir = build_codex_stage_executor_workspace_copy_dir(
                run_id,
                normalized_stage_name,
                project_root=resolved_project_root,
            )
        else:
            workspace_copy_dir = build_codex_executor_workspace_copy_dir(
                run_id,
                executor_session_index,
                project_root=resolved_project_root,
            )
        codex_home_dir = build_executor_codex_home_dir(
            run_id,
            executor_session_index,
            stage_name=normalized_stage_name,
            project_root=resolved_project_root,
        )
        logs_dir = build_executor_logs_dir(
            run_id,
            executor_session_index,
            executor_attempt_index=executor_attempt_index,
            stage_name=normalized_stage_name,
            project_root=resolved_project_root,
        )
        output_dir = build_executor_output_dir(
            run_id,
            executor_session_index,
            executor_attempt_index=executor_attempt_index,
            stage_name=normalized_stage_name,
            project_root=resolved_project_root,
        )
        skill_instance_dir = build_executor_skill_instance_dir(
            run_id,
            executor_session_index,
            stage_name=normalized_stage_name,
            project_root=resolved_project_root,
        )
    return {
        "role": normalized_role,
        "root_dir": str(root_dir),
        "session_root_dir": str(session_root_dir),
        "attempt_root_dir": str(attempt_root_dir),
        "workspace_copy_dir": str(workspace_copy_dir),
        "codex_home_dir": str(codex_home_dir),
        "logs_dir": str(logs_dir),
        "output_dir": str(output_dir),
        "skill_instance_dir": str(skill_instance_dir),
        "stage_name": normalized_stage_name,
    }


def ensure_codex_role_layout(
    *,
    run_id: Any,
    role: Any,
    stage_name: Any | None = None,
    project_root: Any | None = None,
    executor_session_index: int = 1,
    executor_attempt_index: int = 1,
    reviewer_round_index: int = 1,
) -> dict[str, str]:
    normalized_role = normalize_codex_workspace_role(role)
    resolved_project_root = _resolve_project_root(project_root)
    ensure_kwargs: dict[str, Any] = {"project_root": resolved_project_root}
    if normalized_role == "reviewer":
        ensure_kwargs["reviewer_round_index"] = reviewer_round_index
    else:
        ensure_kwargs["executor_session_index"] = executor_session_index
        ensure_kwargs["executor_attempt_index"] = executor_attempt_index
    if str(stage_name or "").strip():
        ensure_kwargs["stage_name"] = stage_name
    ensure_codex_run_layout(run_id, **ensure_kwargs)

    layout = build_codex_role_layout(
        run_id=run_id,
        role=normalized_role,
        stage_name=stage_name,
        project_root=resolved_project_root,
        executor_session_index=executor_session_index,
        executor_attempt_index=executor_attempt_index,
        reviewer_round_index=reviewer_round_index,
    )
    for key in (
        "root_dir",
        "codex_home_dir",
        "logs_dir",
        "output_dir",
        "skill_instance_dir",
    ):
        Path(layout[key]).mkdir(parents=True, exist_ok=True)
    return layout
