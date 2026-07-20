from __future__ import annotations

from pathlib import Path
from typing import Any

from core.codex_run_layout import build_codex_run_dir
from core.experiment_artifact_contracts import (
    build_experiment_results_dir,
    normalize_artifact_scope_id,
)


POLICY_VIOLATION_WRITE_BOUNDARY = "policy_violation_write_boundary"


def _resolve_project_root(project_root: Any | None = None) -> Path:
    if project_root is None:
        return Path(__file__).resolve().parents[1]
    return Path(project_root).resolve()


def _resolve_path(value: Any) -> Path:
    return Path(value).resolve()


def _path_within(candidate: Path, root: Path) -> bool:
    try:
        candidate.relative_to(root)
        return True
    except ValueError:
        return False


def allowed_persistent_write_roots(
    *,
    run_id: Any,
    artifact_scope_id: Any,
    project_root: Any | None = None,
) -> dict[str, str]:
    resolved_project_root = _resolve_project_root(project_root)
    normalized_scope = normalize_artifact_scope_id(artifact_scope_id)
    results_root = Path(
        build_experiment_results_dir(artifact_scope_id=normalized_scope)
        .replace("/workspace/project", str(resolved_project_root).replace("\\", "/"))
    )
    codex_run_dir = build_codex_run_dir(run_id, project_root=resolved_project_root)
    ai4s_datasets_root = resolved_project_root / "ai4s_datasets"
    return {
        "results_scope_root": str(results_root.resolve()),
        "codex_run_root": str(codex_run_dir.resolve()),
        "ai4s_datasets_root": str(ai4s_datasets_root.resolve()),
    }


def is_persistent_write_path_allowed(
    path: Any,
    *,
    run_id: Any,
    artifact_scope_id: Any,
    project_root: Any | None = None,
) -> bool:
    candidate = _resolve_path(path)
    roots = allowed_persistent_write_roots(
        run_id=run_id,
        artifact_scope_id=artifact_scope_id,
        project_root=project_root,
    )
    return any(_path_within(candidate, _resolve_path(root)) for root in roots.values())


def classify_persistent_write_path(
    path: Any,
    *,
    run_id: Any,
    artifact_scope_id: Any,
    project_root: Any | None = None,
) -> str:
    candidate = _resolve_path(path)
    roots = allowed_persistent_write_roots(
        run_id=run_id,
        artifact_scope_id=artifact_scope_id,
        project_root=project_root,
    )
    for name, root in roots.items():
        if _path_within(candidate, _resolve_path(root)):
            return name
    return "outside_allowed_persistent_roots"


def assert_persistent_write_path_allowed(
    path: Any,
    *,
    run_id: Any,
    artifact_scope_id: Any,
    project_root: Any | None = None,
) -> Path:
    candidate = _resolve_path(path)
    if not is_persistent_write_path_allowed(
        candidate,
        run_id=run_id,
        artifact_scope_id=artifact_scope_id,
        project_root=project_root,
    ):
        raise PermissionError(
            f"{POLICY_VIOLATION_WRITE_BOUNDARY}: persistent write path is outside "
            f"allowed roots: {candidate}"
        )
    return candidate
