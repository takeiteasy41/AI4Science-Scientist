from pathlib import Path

from core.codex_role_layout import (
    build_codex_role_layout,
    build_executor_codex_home_dir,
    build_executor_logs_dir,
    build_executor_output_dir,
    build_executor_skill_instance_dir,
    build_reviewer_codex_home_dir,
    build_reviewer_logs_dir,
    build_reviewer_output_dir,
    build_reviewer_skill_instance_dir,
    ensure_codex_role_layout,
)


def test_codex_role_layout_uses_distinct_executor_and_reviewer_paths(tmp_path):
    executor_layout = build_codex_role_layout(
        run_id="run-1",
        role="executor",
        project_root=tmp_path,
        executor_session_index=2,
        executor_attempt_index=1,
    )
    reviewer_layout = build_codex_role_layout(
        run_id="run-1",
        role="reviewer",
        project_root=tmp_path,
        reviewer_round_index=3,
    )

    assert executor_layout["role"] == "executor"
    assert reviewer_layout["role"] == "reviewer"
    assert executor_layout["root_dir"] != reviewer_layout["root_dir"]
    assert executor_layout["codex_home_dir"] != reviewer_layout["codex_home_dir"]
    assert executor_layout["logs_dir"] != reviewer_layout["logs_dir"]
    assert executor_layout["output_dir"] != reviewer_layout["output_dir"]
    assert executor_layout["skill_instance_dir"] != reviewer_layout["skill_instance_dir"]


def test_codex_role_layout_builders_match_expected_subpaths(tmp_path):
    assert build_executor_codex_home_dir("run-9", 1, project_root=tmp_path) == (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / "run-9"
        / "executor"
        / "session_01"
        / "codex_home"
    )
    assert build_executor_logs_dir("run-9", 1, project_root=tmp_path).name == "logs"
    assert build_executor_output_dir("run-9", 1, project_root=tmp_path).name == "output"
    assert build_executor_skill_instance_dir("run-9", 1, project_root=tmp_path) == (
        build_executor_codex_home_dir("run-9", 1, project_root=tmp_path) / "skills"
    )

    assert build_reviewer_codex_home_dir("run-9", 2, project_root=tmp_path) == (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / "run-9"
        / "reviewer"
        / "round_02"
        / "codex_home"
    )
    assert build_reviewer_logs_dir("run-9", 2, project_root=tmp_path).name == "logs"
    assert build_reviewer_output_dir("run-9", 2, project_root=tmp_path).name == "output"
    assert build_reviewer_skill_instance_dir("run-9", 2, project_root=tmp_path) == (
        build_reviewer_codex_home_dir("run-9", 2, project_root=tmp_path) / "skills"
    )


def test_ensure_codex_role_layout_creates_isolated_directories(tmp_path):
    executor_layout = ensure_codex_role_layout(
        run_id="run-2",
        role="executor",
        project_root=tmp_path,
        executor_session_index=1,
        executor_attempt_index=2,
    )
    reviewer_layout = ensure_codex_role_layout(
        run_id="run-2",
        role="reviewer",
        project_root=tmp_path,
        reviewer_round_index=1,
    )

    for layout in (executor_layout, reviewer_layout):
        for key in ("root_dir", "codex_home_dir", "logs_dir", "output_dir", "skill_instance_dir"):
            path = Path(layout[key])
            assert path.exists()
            assert path.is_dir()

    assert executor_layout["codex_home_dir"] != reviewer_layout["codex_home_dir"]
    assert executor_layout["session_root_dir"]
    assert executor_layout["attempt_root_dir"]
