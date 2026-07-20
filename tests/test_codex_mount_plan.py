from core.codex_mount_plan import (
    build_codex_mount_plan,
    render_dry_run_mount_summary,
)


def test_codex_mount_plan_uses_role_specific_workspace_copy_and_scoped_mounts(
    tmp_path,
):
    plan = build_codex_mount_plan(
        run_id="run-123",
        artifact_scope_id="exp-1__abcd",
        role="reviewer",
        project_root=tmp_path,
        reviewer_round_index=3,
    )

    assert plan["role"] == "reviewer"
    assert plan["artifact_scope_id"] == "exp-1__abcd"
    assert plan["workspace_copy_dir"].endswith(
        "experiment_results\\codex_runs\\run-123\\reviewer\\round_03\\workspace_copy"
    ) or plan["workspace_copy_dir"].endswith(
        "experiment_results/codex_runs/run-123/reviewer/round_03/workspace_copy"
    )

    mounts = {item["name"]: item for item in plan["mounts"]}
    assert mounts["workspace_copy"]["container_path"] == "/workspace/project"
    assert mounts["workspace_copy"]["permission"] == "read_only"
    assert mounts["results_root"]["container_path"] == "/workspace/project/results"
    assert mounts["results_root"]["permission"] == "read_only"
    assert mounts["results_root"]["write_scope"] == ""
    assert mounts["experiment_results_root"]["permission"] == "review_round_subtree_writable"
    assert (
        mounts["experiment_results_root"]["write_scope"]
        == "/workspace/project/experiment_results/codex_runs/run-123/reviewer/round_03"
    )
    assert (
        mounts["ai4s_datasets_root"]["container_path"]
        == "/workspace/project/ai4s_datasets"
    )
    assert mounts["ai4s_datasets_root"]["permission"] == "read_only"


def test_render_dry_run_mount_summary_includes_mount_intent(tmp_path):
    plan = build_codex_mount_plan(
        run_id="run-9",
        artifact_scope_id="scope-9",
        role="executor",
        project_root=tmp_path,
        executor_session_index=2,
        executor_attempt_index=1,
    )

    summary = render_dry_run_mount_summary(plan)

    assert "Codex mount plan (executor):" in summary
    assert "- run_id: run-9" in summary
    assert "- artifact_scope_id: scope-9" in summary
    assert "/workspace/project" in summary
    assert "/workspace/project/results" in summary
    assert "/workspace/project/experiment_results" in summary
    assert "/workspace/project/ai4s_datasets" in summary
    assert "write_scope=/workspace/project/results/scope-9" in summary
