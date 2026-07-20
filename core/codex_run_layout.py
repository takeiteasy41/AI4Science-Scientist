from __future__ import annotations

import re
from pathlib import Path
from typing import Any


EXPERIMENT_RESULTS_DIRNAME = "experiment_results"
LEGACY_BACKEND_RUNS_DIRNAME = "legacy_backend_runs"
CODEX_RUNS_DIRNAME = "codex_runs"
CODEX_ASSETS_DIRNAME = "codex_assets"
BACKEND_READINESS_DIRNAME = "backend_readiness"

_SAFE_SEGMENT_PATTERN = re.compile(r"[^A-Za-z0-9_.-]+")
_EXECUTOR_SESSION_DIR_PATTERN = re.compile(r"^session_(\d+)$")
_EXECUTOR_ATTEMPT_DIR_PATTERN = re.compile(r"^attempt_(\d+)$")
_REVIEWER_ROUND_DIR_PATTERN = re.compile(r"^round_(\d+)$")


def _resolve_project_root(project_root: Any | None = None) -> Path:
    if project_root is None:
        return Path(__file__).resolve().parents[1]
    return Path(project_root).resolve()


def _normalize_segment(value: Any, *, fallback: str) -> str:
    normalized = _SAFE_SEGMENT_PATTERN.sub("_", str(value or "").strip()).strip("._-")
    return normalized or fallback


def normalize_codex_run_id(value: Any) -> str:
    return _normalize_segment(value, fallback="unknown_run")


def build_experiment_results_root(*, project_root: Any | None = None) -> Path:
    return _resolve_project_root(project_root) / EXPERIMENT_RESULTS_DIRNAME


def build_legacy_backend_runs_root(*, project_root: Any | None = None) -> Path:
    return (
        build_experiment_results_root(project_root=project_root)
        / LEGACY_BACKEND_RUNS_DIRNAME
    )


def build_codex_runs_root(*, project_root: Any | None = None) -> Path:
    return build_experiment_results_root(project_root=project_root) / CODEX_RUNS_DIRNAME


def build_codex_assets_root(*, project_root: Any | None = None) -> Path:
    return build_experiment_results_root(project_root=project_root) / CODEX_ASSETS_DIRNAME


def build_backend_readiness_root(*, project_root: Any | None = None) -> Path:
    return (
        build_experiment_results_root(project_root=project_root)
        / BACKEND_READINESS_DIRNAME
    )


def build_codex_run_dir(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_runs_root(project_root=project_root) / normalize_codex_run_id(
        run_id
    )


def build_codex_shared_dir(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_run_dir(run_id, project_root=project_root) / "shared"


def build_codex_shared_input_package_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_shared_dir(run_id, project_root=project_root) / "input_package.json"


def build_codex_shared_current_stage_context_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_shared_dir(run_id, project_root=project_root)
        / "current_stage_context.json"
    )


def build_codex_shared_prior_stage_summary_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_shared_dir(run_id, project_root=project_root)
        / "prior_stage_summary.json"
    )


def build_codex_shared_artifact_probe_initial_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_shared_dir(run_id, project_root=project_root)
        / "artifact_probe_initial.json"
    )


def build_codex_shared_artifact_probe_latest_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_shared_dir(run_id, project_root=project_root)
        / "artifact_probe_latest.json"
    )


def build_codex_shared_artifact_validation_summary_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_shared_dir(run_id, project_root=project_root)
        / "artifact_validation_summary.json"
    )


def build_codex_shared_resume_policy_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_shared_dir(run_id, project_root=project_root) / "resume_policy.json"


def build_codex_shared_active_host_run_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_shared_dir(run_id, project_root=project_root) / "active_host_run.json"


def build_codex_shared_active_executor_session_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_shared_dir(run_id, project_root=project_root)
        / "active_executor_session.json"
    )


def build_codex_shared_materials_ledger_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_shared_dir(run_id, project_root=project_root) / "materials_ledger.json"


def build_codex_shared_experiment_materials_handoff_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_shared_dir(run_id, project_root=project_root)
        / "experiment_materials_handoff.json"
    )


def build_codex_shared_final_closure_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_shared_dir(run_id, project_root=project_root) / "final_closure.json"


def build_codex_shared_validation_design_review_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_shared_dir(run_id, project_root=project_root)
        / "validation_design_review.json"
    )


def _normalize_stage_segment(stage_name: Any) -> str:
    normalized = _SAFE_SEGMENT_PATTERN.sub(
        "_",
        str(stage_name or "stage1_basic_validation").strip(),
    ).strip("._-")
    return normalized or "stage1_basic_validation"


def build_codex_stages_root_dir(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_run_dir(run_id, project_root=project_root) / "stages"


def build_codex_stage_dir(
    run_id: Any,
    stage_name: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_stages_root_dir(run_id, project_root=project_root) / _normalize_stage_segment(
        stage_name
    )


def build_codex_stage_context_path(
    run_id: Any,
    stage_name: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_stage_dir(run_id, stage_name, project_root=project_root) / "stage_context.json"


def build_codex_stage_handoff_path(
    run_id: Any,
    stage_name: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_stage_dir(run_id, stage_name, project_root=project_root) / "stage_handoff.json"


def build_codex_stage_record_path(
    run_id: Any,
    stage_name: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_stage_dir(run_id, stage_name, project_root=project_root) / "stage_record.json"


def build_codex_stage_transition_gate_snapshot_path(
    run_id: Any,
    stage_name: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_stage_dir(run_id, stage_name, project_root=project_root)
        / "transition_gate_snapshot.json"
    )


def build_codex_stage_executor_root_dir(
    run_id: Any,
    stage_name: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_stage_dir(run_id, stage_name, project_root=project_root) / "executor"


def build_codex_stage_executor_attempt_dir(
    run_id: Any,
    stage_name: Any,
    attempt_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    try:
        normalized_attempt_index = max(1, int(attempt_index))
    except (TypeError, ValueError):
        normalized_attempt_index = 1
    return (
        build_codex_stage_executor_root_dir(
            run_id,
            stage_name,
            project_root=project_root,
        )
        / f"attempt_{normalized_attempt_index:02d}"
    )


def build_codex_stage_executor_workspace_copy_dir(
    run_id: Any,
    stage_name: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_stage_dir(
            run_id,
            stage_name,
            project_root=project_root,
        )
        / "executor"
        / "workspace_copy"
    )


def build_codex_stage_executor_prompt_path(
    run_id: Any,
    stage_name: Any,
    *,
    attempt_index: Any = 1,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_stage_executor_attempt_dir(
            run_id,
            stage_name,
            attempt_index,
            project_root=project_root,
        )
        / "prompt.txt"
    )


def build_codex_stage_executor_local_output_schema_path(
    run_id: Any,
    stage_name: Any,
    *,
    attempt_index: Any = 1,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_stage_executor_attempt_dir(
            run_id,
            stage_name,
            attempt_index,
            project_root=project_root,
        )
        / "output_schema.json"
    )


def build_codex_stage_reviewer_root_dir(
    run_id: Any,
    stage_name: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_stage_dir(run_id, stage_name, project_root=project_root) / "reviewer"


def build_codex_stage_reviewer_review_dir(
    run_id: Any,
    stage_name: Any,
    review_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    try:
        normalized_index = max(1, int(review_index))
    except (TypeError, ValueError):
        normalized_index = 1
    return (
        build_codex_stage_reviewer_root_dir(
            run_id,
            stage_name,
            project_root=project_root,
        )
        / f"review_{normalized_index:02d}"
    )


def build_codex_stage_reviewer_workspace_copy_dir(
    run_id: Any,
    stage_name: Any,
    review_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_stage_reviewer_review_dir(
            run_id,
            stage_name,
            review_index,
            project_root=project_root,
        )
        / "workspace_copy"
    )


def build_codex_stage_reviewer_input_package_path(
    run_id: Any,
    stage_name: Any,
    review_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_stage_reviewer_review_dir(
            run_id,
            stage_name,
            review_index,
            project_root=project_root,
        )
        / "input_package.json"
    )


def build_codex_stage_reviewer_prompt_path(
    run_id: Any,
    stage_name: Any,
    review_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_stage_reviewer_review_dir(
            run_id,
            stage_name,
            review_index,
            project_root=project_root,
        )
        / "prompt.txt"
    )


def build_codex_stage_reviewer_local_output_schema_path(
    run_id: Any,
    stage_name: Any,
    review_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_stage_reviewer_review_dir(
            run_id,
            stage_name,
            review_index,
            project_root=project_root,
        )
        / "output_schema.json"
    )


def build_codex_executor_root_dir(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_run_dir(run_id, project_root=project_root) / "executor"


def build_codex_executor_session_dir(
    run_id: Any,
    session_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    try:
        normalized_index = max(1, int(session_index))
    except (TypeError, ValueError):
        normalized_index = 1
    return (
        build_codex_executor_root_dir(run_id, project_root=project_root)
        / f"session_{normalized_index:02d}"
    )


def build_codex_executor_attempt_dir(
    run_id: Any,
    session_index: Any,
    attempt_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    try:
        normalized_attempt_index = max(1, int(attempt_index))
    except (TypeError, ValueError):
        normalized_attempt_index = 1
    return (
        build_codex_executor_session_dir(
            run_id,
            session_index,
            project_root=project_root,
        )
        / f"attempt_{normalized_attempt_index:02d}"
    )


def build_codex_executor_workspace_copy_dir(
    run_id: Any,
    executor_session_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_executor_session_dir(
            run_id,
            executor_session_index,
            project_root=project_root,
        )
        / "workspace_copy"
    )


def build_codex_executor_prompt_path(
    run_id: Any,
    executor_session_index: Any,
    *,
    executor_attempt_index: Any = 1,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_executor_attempt_dir(
            run_id,
            executor_session_index,
            executor_attempt_index,
            project_root=project_root,
        )
        / "prompt.txt"
    )


def build_codex_executor_local_output_schema_path(
    run_id: Any,
    executor_session_index: Any,
    *,
    executor_attempt_index: Any = 1,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_executor_attempt_dir(
            run_id,
            executor_session_index,
            executor_attempt_index,
            project_root=project_root,
        )
        / "output_schema.json"
    )


def build_codex_reviewer_root_dir(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_run_dir(run_id, project_root=project_root) / "reviewer"


def build_codex_reviewer_round_dir(
    run_id: Any,
    round_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    try:
        normalized_index = max(1, int(round_index))
    except (TypeError, ValueError):
        normalized_index = 1
    return (
        build_codex_reviewer_root_dir(run_id, project_root=project_root)
        / f"round_{normalized_index:02d}"
    )


def build_codex_reviewer_workspace_copy_dir(
    run_id: Any,
    round_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_reviewer_round_dir(
            run_id,
            round_index,
            project_root=project_root,
        )
        / "workspace_copy"
    )


def build_codex_reviewer_input_package_path(
    run_id: Any,
    round_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_reviewer_round_dir(
            run_id,
            round_index,
            project_root=project_root,
        )
        / "input_package.json"
    )


def build_codex_reviewer_prompt_path(
    run_id: Any,
    round_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_reviewer_round_dir(
            run_id,
            round_index,
            project_root=project_root,
        )
        / "prompt.txt"
    )


def build_codex_reviewer_local_output_schema_path(
    run_id: Any,
    round_index: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return (
        build_codex_reviewer_round_dir(
            run_id,
            round_index,
            project_root=project_root,
        )
        / "output_schema.json"
    )


def build_codex_run_host_status_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_run_dir(run_id, project_root=project_root) / "host_run_status.json"


def build_codex_run_summary_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_run_dir(run_id, project_root=project_root) / "run_summary.json"


def build_codex_workspace_manifest_path(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> Path:
    return build_codex_shared_dir(run_id, project_root=project_root) / "workspace_manifest.json"


def _find_next_index(root_dir: Path, *, pattern: re.Pattern[str]) -> int:
    if not root_dir.exists():
        return 1
    max_index = 0
    for child in root_dir.iterdir():
        if not child.is_dir():
            continue
        match = pattern.match(child.name)
        if not match:
            continue
        try:
            max_index = max(max_index, int(match.group(1)))
        except (TypeError, ValueError):
            continue
    return max_index + 1 if max_index > 0 else 1


def find_next_codex_executor_session_index(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> int:
    return _find_next_index(
        build_codex_executor_root_dir(run_id, project_root=project_root),
        pattern=_EXECUTOR_SESSION_DIR_PATTERN,
    )


def find_next_codex_executor_attempt_index(
    run_id: Any,
    executor_session_index: Any,
    *,
    project_root: Any | None = None,
) -> int:
    return _find_next_index(
        build_codex_executor_session_dir(
            run_id,
            executor_session_index,
            project_root=project_root,
        ),
        pattern=_EXECUTOR_ATTEMPT_DIR_PATTERN,
    )


def find_next_codex_reviewer_round_index(
    run_id: Any,
    *,
    project_root: Any | None = None,
) -> int:
    return _find_next_index(
        build_codex_reviewer_root_dir(run_id, project_root=project_root),
        pattern=_REVIEWER_ROUND_DIR_PATTERN,
    )


def find_next_codex_stage_executor_attempt_index(
    run_id: Any,
    stage_name: Any,
    *,
    project_root: Any | None = None,
) -> int:
    return _find_next_index(
        build_codex_stage_executor_root_dir(
            run_id,
            stage_name,
            project_root=project_root,
        ),
        pattern=_EXECUTOR_ATTEMPT_DIR_PATTERN,
    )


def find_next_codex_stage_reviewer_review_index(
    run_id: Any,
    stage_name: Any,
    *,
    project_root: Any | None = None,
) -> int:
    return _find_next_index(
        build_codex_stage_reviewer_root_dir(
            run_id,
            stage_name,
            project_root=project_root,
        ),
        pattern=re.compile(r"^review_(\d+)$"),
    )


def ensure_codex_run_layout(
    run_id: Any,
    *,
    project_root: Any | None = None,
    stage_name: Any | None = None,
    executor_session_index: int | None = None,
    executor_attempt_index: int | None = None,
    reviewer_round_index: int | None = None,
) -> dict[str, str]:
    run_dir = build_codex_run_dir(run_id, project_root=project_root)
    shared_dir = build_codex_shared_dir(run_id, project_root=project_root)
    executor_root_dir = build_codex_executor_root_dir(
        run_id,
        project_root=project_root,
    )
    reviewer_root_dir = build_codex_reviewer_root_dir(
        run_id,
        project_root=project_root,
    )
    stages_root_dir = build_codex_stages_root_dir(
        run_id,
        project_root=project_root,
    )
    normalized_stage_name = (
        _normalize_stage_segment(stage_name) if str(stage_name or "").strip() else ""
    )
    codex_runs_root = build_codex_runs_root(project_root=project_root)
    codex_assets_root = build_codex_assets_root(project_root=project_root)
    backend_readiness_root = build_backend_readiness_root(project_root=project_root)

    for path in (
        codex_runs_root,
        codex_assets_root,
        backend_readiness_root,
        run_dir,
        shared_dir,
        stages_root_dir,
    ):
        path.mkdir(parents=True, exist_ok=True)
    if not normalized_stage_name:
        for path in (executor_root_dir, reviewer_root_dir):
            path.mkdir(parents=True, exist_ok=True)

    payload = {
        "codex_runs_root": str(codex_runs_root),
        "codex_assets_root": str(codex_assets_root),
        "backend_readiness_root": str(backend_readiness_root),
        "run_dir": str(run_dir),
        "shared_dir": str(shared_dir),
        "executor_root_dir": str(executor_root_dir),
        "reviewer_root_dir": str(reviewer_root_dir),
        "stages_root_dir": str(stages_root_dir),
        "host_run_status_path": str(
            build_codex_run_host_status_path(run_id, project_root=project_root)
        ),
        "run_summary_path": str(
            build_codex_run_summary_path(run_id, project_root=project_root)
        ),
        "workspace_manifest_path": str(
            build_codex_workspace_manifest_path(run_id, project_root=project_root)
        ),
        "resume_policy_path": str(
            build_codex_shared_resume_policy_path(run_id, project_root=project_root)
        ),
        "active_host_run_path": str(
            build_codex_shared_active_host_run_path(
                run_id,
                project_root=project_root,
            )
        ),
        "active_executor_session_path": str(
            build_codex_shared_active_executor_session_path(
                run_id,
                project_root=project_root,
            )
        ),
        "materials_ledger_path": str(
            build_codex_shared_materials_ledger_path(
                run_id,
                project_root=project_root,
            )
        ),
        "experiment_materials_handoff_path": str(
            build_codex_shared_experiment_materials_handoff_path(
                run_id,
                project_root=project_root,
            )
        ),
        "final_closure_path": str(
            build_codex_shared_final_closure_path(
                run_id,
                project_root=project_root,
            )
        ),
    }

    if normalized_stage_name:
        stage_dir = build_codex_stage_dir(
            run_id,
            normalized_stage_name,
            project_root=project_root,
        )
        stage_dir.mkdir(parents=True, exist_ok=True)
        payload["stage_dir"] = str(stage_dir)
        payload["stage_context_path"] = str(
            build_codex_stage_context_path(
                run_id,
                normalized_stage_name,
                project_root=project_root,
            )
        )
        payload["stage_handoff_path"] = str(
            build_codex_stage_handoff_path(
                run_id,
                normalized_stage_name,
                project_root=project_root,
            )
        )
        payload["stage_record_path"] = str(
            build_codex_stage_record_path(
                run_id,
                normalized_stage_name,
                project_root=project_root,
            )
        )
        payload["transition_gate_snapshot_path"] = str(
            build_codex_stage_transition_gate_snapshot_path(
                run_id,
                normalized_stage_name,
                project_root=project_root,
            )
        )
        stage_executor_root_dir = build_codex_stage_executor_root_dir(
            run_id,
            normalized_stage_name,
            project_root=project_root,
        )
        stage_reviewer_root_dir = build_codex_stage_reviewer_root_dir(
            run_id,
            normalized_stage_name,
            project_root=project_root,
        )
        stage_executor_root_dir.mkdir(parents=True, exist_ok=True)
        stage_reviewer_root_dir.mkdir(parents=True, exist_ok=True)
        payload["stage_executor_root_dir"] = str(stage_executor_root_dir)
        payload["stage_reviewer_root_dir"] = str(stage_reviewer_root_dir)

    if executor_session_index is not None and not normalized_stage_name:
        executor_session_dir = build_codex_executor_session_dir(
            run_id,
            executor_session_index,
            project_root=project_root,
        )
        executor_session_dir.mkdir(parents=True, exist_ok=True)
        payload["executor_session_dir"] = str(executor_session_dir)

    if (
        executor_session_index is not None
        and executor_attempt_index is not None
        and not normalized_stage_name
    ):
        executor_attempt_dir = build_codex_executor_attempt_dir(
            run_id,
            executor_session_index,
            executor_attempt_index,
            project_root=project_root,
        )
        executor_attempt_dir.mkdir(parents=True, exist_ok=True)
        payload["executor_attempt_dir"] = str(executor_attempt_dir)
    if (
        normalized_stage_name
        and executor_attempt_index is not None
    ):
        stage_executor_attempt_dir = build_codex_stage_executor_attempt_dir(
            run_id,
            normalized_stage_name,
            executor_attempt_index,
            project_root=project_root,
        )
        stage_executor_attempt_dir.mkdir(parents=True, exist_ok=True)
        payload["stage_executor_attempt_dir"] = str(stage_executor_attempt_dir)

    if reviewer_round_index is not None and not normalized_stage_name:
        reviewer_round_dir = build_codex_reviewer_round_dir(
            run_id,
            reviewer_round_index,
            project_root=project_root,
        )
        reviewer_round_dir.mkdir(parents=True, exist_ok=True)
        payload["reviewer_round_dir"] = str(reviewer_round_dir)
    if normalized_stage_name and reviewer_round_index is not None:
        stage_reviewer_review_dir = build_codex_stage_reviewer_review_dir(
            run_id,
            normalized_stage_name,
            reviewer_round_index,
            project_root=project_root,
        )
        stage_reviewer_review_dir.mkdir(parents=True, exist_ok=True)
        payload["stage_reviewer_review_dir"] = str(stage_reviewer_review_dir)

    return payload
