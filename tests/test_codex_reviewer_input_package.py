from core.codex_reviewer_input_package import build_reviewer_input_package


def test_reviewer_input_package_uses_stage_runtime_defaults():
    package = build_reviewer_input_package(
        run_id="run-1",
        review_round=1,
        current_stage="stage2_real_dataset_validation",
        artifact_scope_id="demo_scope",
        hypothesis="Validate the real-data hypothesis path.",
        objective_summary="Run a real-data validation pass.",
        review_round_limit=2,
        run_manifest_payload={
            "code_entrypoints": [
                "/workspace/project/results/demo_scope/stage2/generated/run_stage2.py"
            ]
        },
        artifact_validation_summary={"status": "ready"},
        artifact_probe_summary={"ready": True},
        executor_summary="Executor finished the stage2 run.",
        commands_run_summary=["python run_stage2.py", "python validate_stage2_artifacts.py"],
        selected_log_excerpts=["metric improved", "validator passed"],
    )

    assert package["schema_version"] == "codex_reviewer_input_package_v1"
    assert package["run_id"] == "run-1"
    assert package["review_round"] == 1
    assert package["current_stage"] == "stage2_real_dataset_validation"
    assert package["artifact_scope_id"] == "demo_scope"
    assert package["hypothesis"] == "Validate the real-data hypothesis path."
    assert package["objective_summary"] == "Run a real-data validation pass."
    assert package["stage_goal"]
    assert "real, traceable" in package["stage_goal"]
    assert package["review_budget"] == 2
    assert package["review_round_limit"] == 2
    assert package["stage_specific_reviewer_focus"]
    assert "real-data executable path" in package["stage_specific_reviewer_focus"]
    assert package["project_reviewer_contract_for_llm"]
    assert package["stage_artifact_paths"]["stage_generated_dir"].endswith(
        "/results/demo_scope/stage2/generated"
    )
    assert package["code_entrypoints"] == [
        "/workspace/project/results/demo_scope/stage2/generated/run_stage2.py"
    ]
    assert package["canonical_artifact_paths"]["metrics_json"].endswith(
        "/results/demo_scope/metrics.json"
    )
    assert package["artifact_validation_summary"]["status"] == "ready"
    assert package["artifact_probe_summary"]["ready"] is True
    assert package["executor_summary"] == "Executor finished the stage2 run."
    assert package["commands_run_summary"] == [
        "python run_stage2.py",
        "python validate_stage2_artifacts.py",
    ]
    assert package["selected_log_excerpts"] == ["metric improved", "validator passed"]


def test_reviewer_input_package_prefers_explicit_entrypoints_and_normalizes_defaults():
    package = build_reviewer_input_package(
        run_id="run-2",
        review_round="3",
        current_stage="stage1",
        artifact_scope_id="demo_scope",
        stage_goal="Explicit goal",
        review_budget=None,
        review_round_limit=None,
        code_entrypoints=["/workspace/project/results/demo_scope/stage1/generated/run.py"],
        run_manifest_payload={"code_entrypoints": ["/workspace/project/results/ignored.py"]},
        commands_run_summary="python run.py",
        selected_log_excerpts=["log excerpt"],
    )

    assert package["current_stage"] == "stage1_basic_validation"
    assert package["review_round"] == 3
    assert package["review_round_limit"] == 2
    assert package["review_budget"] == 0
    assert package["stage_goal"] == "Explicit goal"
    assert package["code_entrypoints"] == [
        "/workspace/project/results/demo_scope/stage1/generated/run.py"
    ]
    assert package["commands_run_summary"] == ["python run.py"]
    assert package["selected_log_excerpts"] == ["log excerpt"]


def test_reviewer_input_package_extracts_path_from_object_code_entrypoints():
    package = build_reviewer_input_package(
        run_id="run-3",
        review_round=1,
        current_stage="stage1_basic_validation",
        run_manifest_payload={
            "code_entrypoints": [
                {
                    "path": "/workspace/project/results/demo_scope/stage1/generated/run_stage1.py",
                    "role": "stage_owned_entrypoint",
                    "command": "python /workspace/project/results/demo_scope/stage1/generated/run_stage1.py",
                }
            ]
        },
    )

    assert package["code_entrypoints"] == [
        "/workspace/project/results/demo_scope/stage1/generated/run_stage1.py"
    ]
