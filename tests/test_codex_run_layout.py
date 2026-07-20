from pathlib import Path

from core.codex_run_layout import (
    build_backend_readiness_root,
    build_codex_assets_root,
    build_codex_executor_attempt_dir,
    build_codex_executor_local_output_schema_path,
    build_codex_executor_prompt_path,
    build_codex_executor_session_dir,
    build_codex_shared_resume_policy_path,
    build_codex_reviewer_round_dir,
    build_codex_reviewer_input_package_path,
    build_codex_reviewer_local_output_schema_path,
    build_codex_reviewer_prompt_path,
    build_codex_run_dir,
    build_codex_runs_root,
    build_codex_shared_dir,
    build_codex_shared_artifact_probe_initial_path,
    build_codex_shared_artifact_probe_latest_path,
    build_codex_shared_artifact_validation_summary_path,
    build_codex_shared_current_stage_context_path,
    build_codex_shared_input_package_path,
    build_codex_shared_prior_stage_summary_path,
    build_codex_stage_executor_attempt_dir,
    build_codex_stage_reviewer_review_dir,
    build_legacy_backend_runs_root,
    ensure_codex_run_layout,
    find_next_codex_executor_attempt_index,
    find_next_codex_executor_session_index,
    find_next_codex_reviewer_round_index,
    normalize_codex_run_id,
)


def test_normalize_codex_run_id_sanitizes_unsafe_characters():
    assert normalize_codex_run_id(" run id/with spaces ") == "run_id_with_spaces"
    assert normalize_codex_run_id("") == "unknown_run"


def test_codex_run_layout_builders_use_experiment_results_subtrees(tmp_path):
    run_id = "run-123"

    assert build_legacy_backend_runs_root(project_root=tmp_path) == (
        tmp_path / "experiment_results" / "legacy_backend_runs"
    )
    assert build_codex_runs_root(project_root=tmp_path) == (
        tmp_path / "experiment_results" / "codex_runs"
    )
    assert build_codex_run_dir(run_id, project_root=tmp_path) == (
        tmp_path / "experiment_results" / "codex_runs" / run_id
    )
    assert build_codex_shared_dir(run_id, project_root=tmp_path) == (
        tmp_path / "experiment_results" / "codex_runs" / run_id / "shared"
    )
    assert build_codex_executor_session_dir(
        run_id,
        2,
        project_root=tmp_path,
    ) == (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / run_id
        / "executor"
        / "session_02"
    )
    assert build_codex_executor_attempt_dir(
        run_id,
        2,
        3,
        project_root=tmp_path,
    ) == (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / run_id
        / "executor"
        / "session_02"
        / "attempt_03"
    )
    assert build_codex_reviewer_round_dir(
        run_id,
        3,
        project_root=tmp_path,
    ) == (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / run_id
        / "reviewer"
        / "round_03"
    )
    assert build_codex_assets_root(project_root=tmp_path) == (
        tmp_path / "experiment_results" / "codex_assets"
    )
    assert build_backend_readiness_root(project_root=tmp_path) == (
        tmp_path / "experiment_results" / "backend_readiness"
    )
    assert build_codex_shared_input_package_path(
        run_id,
        project_root=tmp_path,
    ) == (
        tmp_path / "experiment_results" / "codex_runs" / run_id / "shared" / "input_package.json"
    )
    assert build_codex_shared_current_stage_context_path(
        run_id,
        project_root=tmp_path,
    ) == (
        tmp_path / "experiment_results" / "codex_runs" / run_id / "shared" / "current_stage_context.json"
    )
    assert build_codex_shared_prior_stage_summary_path(
        run_id,
        project_root=tmp_path,
    ) == (
        tmp_path / "experiment_results" / "codex_runs" / run_id / "shared" / "prior_stage_summary.json"
    )
    assert build_codex_shared_artifact_probe_initial_path(
        run_id,
        project_root=tmp_path,
    ) == (
        tmp_path / "experiment_results" / "codex_runs" / run_id / "shared" / "artifact_probe_initial.json"
    )
    assert build_codex_shared_artifact_probe_latest_path(
        run_id,
        project_root=tmp_path,
    ) == (
        tmp_path / "experiment_results" / "codex_runs" / run_id / "shared" / "artifact_probe_latest.json"
    )
    assert build_codex_shared_artifact_validation_summary_path(
        run_id,
        project_root=tmp_path,
    ) == (
        tmp_path / "experiment_results" / "codex_runs" / run_id / "shared" / "artifact_validation_summary.json"
    )
    assert build_codex_shared_resume_policy_path(
        run_id,
        project_root=tmp_path,
    ) == (
        tmp_path / "experiment_results" / "codex_runs" / run_id / "shared" / "resume_policy.json"
    )
    assert build_codex_executor_prompt_path(
        run_id,
        1,
        executor_attempt_index=2,
        project_root=tmp_path,
    ) == (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / run_id
        / "executor"
        / "session_01"
        / "attempt_02"
        / "prompt.txt"
    )
    assert build_codex_executor_local_output_schema_path(
        run_id,
        1,
        executor_attempt_index=2,
        project_root=tmp_path,
    ) == (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / run_id
        / "executor"
        / "session_01"
        / "attempt_02"
        / "output_schema.json"
    )
    assert build_codex_reviewer_input_package_path(
        run_id,
        1,
        project_root=tmp_path,
    ) == (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / run_id
        / "reviewer"
        / "round_01"
        / "input_package.json"
    )
    assert build_codex_reviewer_prompt_path(
        run_id,
        1,
        project_root=tmp_path,
    ) == (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / run_id
        / "reviewer"
        / "round_01"
        / "prompt.txt"
    )
    assert build_codex_reviewer_local_output_schema_path(
        run_id,
        1,
        project_root=tmp_path,
    ) == (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / run_id
        / "reviewer"
        / "round_01"
        / "output_schema.json"
    )

def test_ensure_codex_run_layout_creates_expected_directories(tmp_path):
    payload = ensure_codex_run_layout(
        "run-xyz",
        project_root=tmp_path,
        executor_session_index=1,
        executor_attempt_index=2,
        reviewer_round_index=2,
    )

    expected_dirs = [
        Path(payload["codex_runs_root"]),
        Path(payload["codex_assets_root"]),
        Path(payload["backend_readiness_root"]),
        Path(payload["run_dir"]),
        Path(payload["shared_dir"]),
        Path(payload["executor_root_dir"]),
        Path(payload["reviewer_root_dir"]),
        Path(payload["executor_session_dir"]),
        Path(payload["executor_attempt_dir"]),
        Path(payload["reviewer_round_dir"]),
    ]

    for path in expected_dirs:
        assert path.exists()
        assert path.is_dir()

    assert payload["host_run_status_path"].endswith("host_run_status.json")
    assert payload["run_summary_path"].endswith("run_summary.json")
    assert payload["workspace_manifest_path"].endswith("workspace_manifest.json")
    assert payload["resume_policy_path"].endswith("resume_policy.json")


def test_ensure_codex_run_layout_creates_stage_scoped_attempt_and_review_dirs(tmp_path):
    payload = ensure_codex_run_layout(
        "run-stage",
        project_root=tmp_path,
        stage_name="stage2_real_dataset_validation",
        executor_session_index=2,
        executor_attempt_index=3,
        reviewer_round_index=4,
    )

    assert Path(payload["stage_dir"]).exists()
    assert Path(payload["stage_executor_root_dir"]).exists()
    assert Path(payload["stage_reviewer_root_dir"]).exists()
    assert Path(payload["stage_executor_attempt_dir"]).exists()
    assert Path(payload["stage_reviewer_review_dir"]).exists()
    assert payload["stage_executor_attempt_dir"] == str(
        build_codex_stage_executor_attempt_dir(
            "run-stage",
            "stage2_real_dataset_validation",
            3,
            project_root=tmp_path,
        )
    )
    assert payload["stage_reviewer_review_dir"] == str(
        build_codex_stage_reviewer_review_dir(
            "run-stage",
            "stage2_real_dataset_validation",
            4,
            project_root=tmp_path,
        )
    )


def test_next_codex_run_indices_increment_from_existing_sessions_and_attempts(tmp_path):
    run_id = "run-resume"
    build_codex_executor_attempt_dir(run_id, 1, 1, project_root=tmp_path).mkdir(
        parents=True,
        exist_ok=True,
    )
    build_codex_executor_attempt_dir(run_id, 1, 2, project_root=tmp_path).mkdir(
        parents=True,
        exist_ok=True,
    )
    build_codex_executor_attempt_dir(run_id, 2, 1, project_root=tmp_path).mkdir(
        parents=True,
        exist_ok=True,
    )
    build_codex_reviewer_round_dir(run_id, 1, project_root=tmp_path).mkdir(
        parents=True,
        exist_ok=True,
    )

    assert find_next_codex_executor_session_index(
        run_id,
        project_root=tmp_path,
    ) == 3
    assert find_next_codex_executor_attempt_index(
        run_id,
        1,
        project_root=tmp_path,
    ) == 3
    assert find_next_codex_reviewer_round_index(
        run_id,
        project_root=tmp_path,
    ) == 2
