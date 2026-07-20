from __future__ import annotations

import ast
from pathlib import Path
from typing import Any


SUPPORTED_CODEX_WORKSPACE_ROLES = ("executor", "reviewer")

EXECUTOR_WORKSPACE_COPY_INCLUDE_PATHS = (
    "core/ai4s_dataset_registry.py",
    "core/artifact_validator.py",
    "core/dataset_selector.py",
    "core/experiment_artifact_contracts.py",
    "core/experiment_manifest_contracts.py",
    "core/experiment_schema.py",
    "core/experiment_stage_contracts.py",
    "core/experiment_validator_texts.py",
    "core/experiment_writer_contracts.py",
    "core/project_reviewer_contract.py",
    "core/stage2_artifact_normalizer.py",
    "core/stage_progression_policy.py",
    "core/stage_runtime_config.py",
    "resources/codex_schemas",
    "resources/experiment_validation_codex_cli_migration_blueprint.md",
    "resources/experiment_validation_codex_preimplementation_checklist.md",
    "resources/experiment_validation_live_startup_path.md",
    "config.yaml",
    "AGENTS.md",
)

REVIEWER_WORKSPACE_COPY_INCLUDE_PATHS = (
    "core/artifact_validator.py",
    "core/experiment_artifact_contracts.py",
    "core/experiment_manifest_contracts.py",
    "core/experiment_schema.py",
    "core/experiment_stage_contracts.py",
    "core/experiment_validator_texts.py",
    "core/experiment_writer_contracts.py",
    "core/project_reviewer_contract.py",
    "core/stage2_artifact_normalizer.py",
    "core/stage_progression_policy.py",
    "core/stage_runtime_config.py",
    "resources/codex_schemas",
    "resources/experiment_validation_codex_cli_migration_blueprint.md",
    "resources/experiment_validation_codex_preimplementation_checklist.md",
    "resources/experiment_validation_live_startup_path.md",
    "config.yaml",
    "AGENTS.md",
)

WORKSPACE_COPY_EXCLUDED_TOP_LEVEL = (
    ".git",
    ".pytest_cache",
    "results",
    "experiment_results",
    "ai4s_datasets",
    "run_logs",
    "experiment_checkpoints",
    "__pycache__",
)

WORKSPACE_COPY_EXCLUDED_NAMES = (
    ".git",
    ".pytest_cache",
    "__pycache__",
    ".env",
    ".cache",
    "cache",
    ".mypy_cache",
    ".ruff_cache",
    ".coverage",
    ".tox",
    ".venv",
    "node_modules",
)

WORKSPACE_COPY_EXCLUDED_PREFIXES = (
    "tmp_",
)

WORKSPACE_COPY_EXCLUDED_SUFFIXES = (
    ".pyc",
    ".pyo",
    ".tmp",
)

WORKSPACE_COPY_EXCLUDED_RELATIVE_PATH_PREFIXES = (
    "agents/critic.py",
    "agents/cross_debate.py",
    "agents/domain_adapter.py",
    "agents/domain_keywords.py",
    "agents/generator.py",
    "agents/hypothesis_grafting.py",
    "agents/hypothesis_validator.py",
    "agents/judge.py",
    "agents/librarian.py",
    "agents/literature_connectors.py",
    "agents/math_verifier.py",
    "agents/paper_quality_guard.py",
    "agents/paper_writer.py",
    "agents/result_analyzer.py",
    "agents/semantic_filter.py",
    "core/multimodal_writeup",
    "core/multimodal_paper.py",
    "resources/AI co-scientist.pdf",
    "resources/DeepScientist.pdf",
    "resources/OmniScientist.pdf",
    "resources/LAUNCHING THE GENESIS MISSION.txt",
    "resources/message.txt",
    "resources/scimaster",
    "resources/yuanbao",
    "resources/hypothesis_generation_",
    "workflows",
)

WORKSPACE_COPY_BIND_MOUNT_PLACEHOLDER_DIRS = (
    "results",
    "experiment_results",
    "ai4s_datasets",
)

CONTAINER_PROJECT_ROOT = "/workspace/project"
CONTAINER_RESULTS_ROOT = f"{CONTAINER_PROJECT_ROOT}/results"
CONTAINER_EXPERIMENT_RESULTS_ROOT = f"{CONTAINER_PROJECT_ROOT}/experiment_results"
CONTAINER_AI4S_DATASETS_ROOT = f"{CONTAINER_PROJECT_ROOT}/ai4s_datasets"
CONTAINER_TMP_ROOT = "/workspace/tmp"


def _resolve_project_root(project_root: Any | None = None) -> Path:
    if project_root is None:
        return Path(__file__).resolve().parents[1]
    return Path(project_root).resolve()


def _normalize_module_name(module_name: Any) -> str:
    return ".".join(part for part in str(module_name or "").strip().split(".") if part)


def _resolve_local_python_module_relative_path(
    module_name: Any,
    *,
    project_root: Path,
) -> str:
    normalized_module_name = _normalize_module_name(module_name)
    if not normalized_module_name.startswith("core"):
        return ""
    module_parts = [part for part in normalized_module_name.split(".") if part]
    if not module_parts:
        return ""
    candidate_root = project_root.joinpath(*module_parts)
    for candidate_path in (
        candidate_root.with_suffix(".py"),
        candidate_root / "__init__.py",
    ):
        if candidate_path.exists():
            return str(candidate_path.relative_to(project_root)).replace("\\", "/")
    return ""


def normalize_codex_workspace_role(role: Any) -> str:
    normalized = str(role or "executor").strip().lower()
    if normalized not in SUPPORTED_CODEX_WORKSPACE_ROLES:
        return "executor"
    return normalized


def should_exclude_workspace_copy_name(name: Any) -> bool:
    normalized = str(name or "").strip()
    if not normalized:
        return False
    if normalized in WORKSPACE_COPY_EXCLUDED_NAMES:
        return True
    if any(normalized.startswith(prefix) for prefix in WORKSPACE_COPY_EXCLUDED_PREFIXES):
        return True
    if any(normalized.endswith(suffix) for suffix in WORKSPACE_COPY_EXCLUDED_SUFFIXES):
        return True
    return False


def _normalize_relative_workspace_copy_path(relative_path: Any) -> str:
    return str(relative_path or "").strip().replace("\\", "/").strip("/")


def should_exclude_workspace_copy_relative_path(relative_path: Any) -> bool:
    normalized = _normalize_relative_workspace_copy_path(relative_path)
    if not normalized:
        return False
    for prefix in WORKSPACE_COPY_EXCLUDED_RELATIVE_PATH_PREFIXES:
        normalized_prefix = _normalize_relative_workspace_copy_path(prefix)
        if not normalized_prefix:
            continue
        if (
            normalized == normalized_prefix
            or normalized.startswith(normalized_prefix + "/")
            or normalized.startswith(normalized_prefix)
        ):
            return True
    return False


def _should_allow_workspace_copy_dependency_path(relative_path: Any) -> bool:
    normalized = _normalize_relative_workspace_copy_path(relative_path)
    if not normalized:
        return False
    parts = [part for part in normalized.split("/") if part]
    if any(should_exclude_workspace_copy_name(part) for part in parts):
        return False
    return not should_exclude_workspace_copy_relative_path(normalized)


def _extract_local_workspace_copy_dependencies(
    relative_path: Any,
    *,
    project_root: Path,
) -> list[str]:
    normalized = _normalize_relative_workspace_copy_path(relative_path)
    if not normalized.startswith("core/") or not normalized.endswith(".py"):
        return []
    source_path = (project_root / normalized).resolve()
    if not source_path.exists():
        return []
    try:
        source_text = source_path.read_text(encoding="utf-8")
        parsed = ast.parse(source_text)
    except (OSError, UnicodeDecodeError, SyntaxError):
        return []

    dependencies: list[str] = []
    seen: set[str] = set()
    for node in parsed.body:
        candidate_modules: list[str] = []
        if isinstance(node, ast.ImportFrom):
            if node.level:
                continue
            normalized_module = _normalize_module_name(node.module)
            if normalized_module == "core":
                candidate_modules.extend(
                    f"core.{alias.name}"
                    for alias in node.names
                    if str(alias.name or "").strip()
                )
            elif normalized_module.startswith("core."):
                candidate_modules.append(normalized_module)
        elif isinstance(node, ast.Import):
            candidate_modules.extend(
                _normalize_module_name(alias.name)
                for alias in node.names
                if _normalize_module_name(alias.name).startswith("core.")
            )

        for candidate_module in candidate_modules:
            dependency_relative_path = _resolve_local_python_module_relative_path(
                candidate_module,
                project_root=project_root,
            )
            if (
                dependency_relative_path
                and dependency_relative_path not in seen
                and _should_allow_workspace_copy_dependency_path(
                    dependency_relative_path
                )
            ):
                seen.add(dependency_relative_path)
                dependencies.append(dependency_relative_path)
    return dependencies


def _expand_workspace_copy_include_paths(
    include_paths: list[str] | tuple[str, ...],
    *,
    project_root: Path,
) -> list[str]:
    expanded_paths: list[str] = []
    visited: set[str] = set()

    def visit(relative_path: Any) -> None:
        normalized = _normalize_relative_workspace_copy_path(relative_path)
        if not normalized or normalized in visited:
            return
        visited.add(normalized)
        expanded_paths.append(normalized)
        for dependency_path in _extract_local_workspace_copy_dependencies(
            normalized,
            project_root=project_root,
        ):
            visit(dependency_path)

    for relative_path in include_paths:
        visit(relative_path)
    return expanded_paths


def _discover_workspace_copy_core_python_paths(
    *,
    project_root: Path,
) -> list[str]:
    core_root = project_root / "core"
    if not core_root.exists():
        return []
    discovered_paths: list[str] = []
    for candidate_path in sorted(core_root.rglob("*.py")):
        try:
            relative_path = str(candidate_path.relative_to(project_root)).replace(
                "\\",
                "/",
            )
        except ValueError:
            continue
        if _should_allow_workspace_copy_dependency_path(relative_path):
            discovered_paths.append(relative_path)
    return discovered_paths


def _get_workspace_copy_include_paths_for_role(
    *,
    role: Any,
    project_root: Any | None = None,
) -> list[str]:
    normalized_role = normalize_codex_workspace_role(role)
    resolved_project_root = _resolve_project_root(project_root)
    include_paths = (
        list(REVIEWER_WORKSPACE_COPY_INCLUDE_PATHS)
        if normalized_role == "reviewer"
        else list(EXECUTOR_WORKSPACE_COPY_INCLUDE_PATHS)
    )
    include_paths.extend(
        _discover_workspace_copy_core_python_paths(
            project_root=resolved_project_root,
        )
    )
    return _expand_workspace_copy_include_paths(
        include_paths,
        project_root=resolved_project_root,
    )


def should_copy_workspace_relative_path(relative_path: Any) -> bool:
    return should_copy_workspace_relative_path_for_role(
        relative_path,
        role="executor",
    )


def should_copy_workspace_relative_path_for_role(
    relative_path: Any,
    *,
    role: Any,
    project_root: Any | None = None,
) -> bool:
    normalized = _normalize_relative_workspace_copy_path(relative_path)
    if not normalized:
        return False
    include_paths = _get_workspace_copy_include_paths_for_role(
        role=role,
        project_root=project_root,
    )
    if not any(
        normalized == _normalize_relative_workspace_copy_path(item)
        or normalized.startswith(_normalize_relative_workspace_copy_path(item) + "/")
        for item in include_paths
        if _normalize_relative_workspace_copy_path(item)
    ):
        return False
    parts = [part for part in normalized.split("/") if part]
    if any(should_exclude_workspace_copy_name(part) for part in parts):
        return False
    return not should_exclude_workspace_copy_relative_path(normalized)


def build_workspace_copy_policy(
    *,
    mode: Any = "executor",
    project_root: Any | None = None,
) -> dict[str, Any]:
    resolved_project_root = _resolve_project_root(project_root)
    role = normalize_codex_workspace_role(mode)
    include_paths = _get_workspace_copy_include_paths_for_role(
        role=role,
        project_root=resolved_project_root,
    )
    results_permission = (
        "read_only" if role == "reviewer" else "artifact_scope_subtree_writable"
    )
    experiment_results_permission = (
        "review_round_subtree_writable"
        if role == "reviewer"
        else "run_subtree_writable"
    )
    datasets_permission = "read_only" if role == "reviewer" else "writable"
    return {
        "role": role,
        "project_root": str(resolved_project_root),
        "workspace_copy_read_only_intent": True,
        "repo_relative_include_paths": include_paths,
        "excluded_top_level_paths": list(WORKSPACE_COPY_EXCLUDED_TOP_LEVEL),
        "excluded_names": list(WORKSPACE_COPY_EXCLUDED_NAMES),
        "excluded_prefixes": list(WORKSPACE_COPY_EXCLUDED_PREFIXES),
        "excluded_suffixes": list(WORKSPACE_COPY_EXCLUDED_SUFFIXES),
        "excluded_relative_path_prefixes": list(
            WORKSPACE_COPY_EXCLUDED_RELATIVE_PATH_PREFIXES
        ),
        "bind_mount_placeholder_dirs": list(WORKSPACE_COPY_BIND_MOUNT_PLACEHOLDER_DIRS),
        "keep_workspace_copy_on_success": False,
        "keep_workspace_copy_on_failure": True,
        "keep_workspace_copy_on_debug": True,
        "container_paths": {
            "project_root": CONTAINER_PROJECT_ROOT,
            "results_root": CONTAINER_RESULTS_ROOT,
            "experiment_results_root": CONTAINER_EXPERIMENT_RESULTS_ROOT,
            "ai4s_datasets_root": CONTAINER_AI4S_DATASETS_ROOT,
            "tmp_root": CONTAINER_TMP_ROOT,
        },
        "copy_mount_matrix": [
            {
                "host_content": "repository_source_snapshot",
                "container_path": CONTAINER_PROJECT_ROOT,
                "mode": "workspace_copy",
                "permission": "read_only",
            },
            {
                "host_content": "results",
                "container_path": CONTAINER_RESULTS_ROOT,
                "mode": "bind_mount",
                "permission": results_permission,
            },
            {
                "host_content": "experiment_results",
                "container_path": CONTAINER_EXPERIMENT_RESULTS_ROOT,
                "mode": "bind_mount",
                "permission": experiment_results_permission,
            },
            {
                "host_content": "ai4s_datasets",
                "container_path": CONTAINER_AI4S_DATASETS_ROOT,
                "mode": "bind_mount",
                "permission": datasets_permission,
            },
            {
                "host_content": "container_ephemeral",
                "container_path": CONTAINER_TMP_ROOT,
                "mode": "container_local",
                "permission": "writable_nonpersistent",
            },
        ],
    }
