from pathlib import Path

import pytest

from core.codex_write_boundary import (
    POLICY_VIOLATION_WRITE_BOUNDARY,
    allowed_persistent_write_roots,
    assert_persistent_write_path_allowed,
    classify_persistent_write_path,
    is_persistent_write_path_allowed,
)


def test_allowed_persistent_write_roots_match_clarified_policy(tmp_path):
    roots = allowed_persistent_write_roots(
        run_id="run-1",
        artifact_scope_id="exp_scope_demo",
        project_root=tmp_path,
    )

    assert roots["results_scope_root"] == str(
        (tmp_path / "results" / "exp_scope_demo").resolve()
    )
    assert roots["codex_run_root"] == str(
        (tmp_path / "experiment_results" / "codex_runs" / "run-1").resolve()
    )
    assert roots["ai4s_datasets_root"] == str(
        (tmp_path / "ai4s_datasets").resolve()
    )


def test_persistent_write_boundary_allows_only_expected_host_roots(tmp_path):
    allowed_results_path = tmp_path / "results" / "exp_scope_demo" / "stage1" / "metrics.json"
    allowed_run_path = (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / "run-1"
        / "executor"
        / "session_01"
        / "attempt_01"
        / "final_message.json"
    )
    allowed_dataset_path = tmp_path / "ai4s_datasets" / "huggingface" / "dataset.json"
    forbidden_source_path = tmp_path / "core" / "settings.py"
    forbidden_checkpoint_path = (
        tmp_path / "experiment_checkpoints" / "exp-1.json"
    )

    for path in (
        allowed_results_path,
        allowed_run_path,
        allowed_dataset_path,
    ):
        assert is_persistent_write_path_allowed(
            path,
            run_id="run-1",
            artifact_scope_id="exp_scope_demo",
            project_root=tmp_path,
        )

    for path in (
        forbidden_source_path,
        forbidden_checkpoint_path,
    ):
        assert not is_persistent_write_path_allowed(
            path,
            run_id="run-1",
            artifact_scope_id="exp_scope_demo",
            project_root=tmp_path,
        )

    assert (
        classify_persistent_write_path(
            allowed_results_path,
            run_id="run-1",
            artifact_scope_id="exp_scope_demo",
            project_root=tmp_path,
        )
        == "results_scope_root"
    )
    assert (
        classify_persistent_write_path(
            forbidden_source_path,
            run_id="run-1",
            artifact_scope_id="exp_scope_demo",
            project_root=tmp_path,
        )
        == "outside_allowed_persistent_roots"
    )


def test_assert_persistent_write_path_allowed_raises_for_out_of_scope_path(tmp_path):
    forbidden_path = tmp_path / "core" / "settings.py"

    with pytest.raises(PermissionError) as exc:
        assert_persistent_write_path_allowed(
            forbidden_path,
            run_id="run-1",
            artifact_scope_id="exp_scope_demo",
            project_root=tmp_path,
        )

    assert POLICY_VIOLATION_WRITE_BOUNDARY in str(exc.value)
