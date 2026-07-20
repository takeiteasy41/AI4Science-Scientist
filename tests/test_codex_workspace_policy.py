from pathlib import Path

from core.codex_workspace_builder import (
    build_workspace_copy,
    build_workspace_copy_manifest,
)
from core.codex_workspace_policy import (
    build_workspace_copy_policy,
    should_copy_workspace_relative_path,
    should_exclude_workspace_copy_name,
)


def test_workspace_copy_policy_uses_expected_include_and_exclude_lists(tmp_path):
    policy = build_workspace_copy_policy(mode="reviewer", project_root=tmp_path)

    assert policy["role"] == "reviewer"
    assert policy["workspace_copy_read_only_intent"] is True
    assert "core/artifact_validator.py" in policy["repo_relative_include_paths"]
    assert "core/stage_runtime_config.py" in policy["repo_relative_include_paths"]
    assert "workflows" not in policy["repo_relative_include_paths"]
    assert "resources/codex_schemas" in policy["repo_relative_include_paths"]
    assert (
        "resources/experiment_validation_codex_cli_migration_blueprint.md"
        in policy["repo_relative_include_paths"]
    )
    assert "results" in policy["excluded_top_level_paths"]
    assert "experiment_results" in policy["excluded_top_level_paths"]
    assert "ai4s_datasets" in policy["excluded_top_level_paths"]
    assert "workflows" in policy["excluded_relative_path_prefixes"]
    assert "agents/librarian.py" in policy["excluded_relative_path_prefixes"]
    assert policy["bind_mount_placeholder_dirs"] == [
        "results",
        "experiment_results",
        "ai4s_datasets",
    ]
    assert ".env" in policy["excluded_names"]
    assert "cache" in policy["excluded_names"]
    assert ".cache" in policy["excluded_names"]


def test_workspace_copy_relative_path_filters_excluded_entries():
    assert should_copy_workspace_relative_path("core/artifact_validator.py") is True
    assert should_copy_workspace_relative_path("core/atomic_persistence.py") is True
    assert should_copy_workspace_relative_path("core/benchmark_stage_artifacts.py") is True
    assert should_copy_workspace_relative_path("core/experiment_materials.py") is True
    assert should_copy_workspace_relative_path("core/state_evidence.py") is True
    assert should_copy_workspace_relative_path("core/stage_runtime_config.py") is True
    assert (
        should_copy_workspace_relative_path(
            "resources/experiment_validation_codex_cli_migration_blueprint.md"
        )
        is True
    )
    assert should_copy_workspace_relative_path("agents/__pycache__/x.pyc") is False
    assert should_copy_workspace_relative_path("agents/librarian.py") is False
    assert should_copy_workspace_relative_path("core/cache/session.json") is False
    assert should_copy_workspace_relative_path("core/.cache/runtime.db") is False
    assert should_copy_workspace_relative_path("core/multimodal_paper.py") is False
    assert should_copy_workspace_relative_path("core/multimodal_writeup/template.tex") is False
    assert should_copy_workspace_relative_path("results/output.json") is False
    assert should_copy_workspace_relative_path("workflows/discovery_loop.py") is False
    assert (
        should_copy_workspace_relative_path(
            "resources/hypothesis_generation_initial_blueprint.md"
        )
        is False
    )
    assert should_copy_workspace_relative_path(".env") is False
    assert should_exclude_workspace_copy_name("__pycache__") is True
    assert should_exclude_workspace_copy_name("cache") is True
    assert should_exclude_workspace_copy_name(".cache") is True
    assert should_exclude_workspace_copy_name("tmp_debug.txt") is True


def test_workspace_copy_builder_creates_copy_and_manifest(tmp_path):
    (tmp_path / "core").mkdir()
    (
        tmp_path / "core" / "atomic_persistence.py"
    ).write_text("def atomic_write_json(*args, **kwargs):\n    return None\n", encoding="utf-8")
    (
        tmp_path / "core" / "ai4s_dataset_registry.py"
    ).write_text(
        "from core.atomic_persistence import atomic_write_json\n",
        encoding="utf-8",
    )
    (
        tmp_path / "core" / "dataset_selector.py"
    ).write_text(
        "from core.ai4s_dataset_registry import load_ai4s_dataset_catalog_entries\n",
        encoding="utf-8",
    )
    (
        tmp_path / "core" / "benchmark_stage_artifacts.py"
    ).write_text(
        "from core.experiment_artifact_contracts import build_stage_artifact_dir\n",
        encoding="utf-8",
    )
    (
        tmp_path / "core" / "experiment_final_closure.py"
    ).write_text(
        "from core.codex_run_layout import build_codex_run_summary_path\n",
        encoding="utf-8",
    )
    (
        tmp_path / "core" / "experiment_materials.py"
    ).write_text(
        "from core.experiment_final_closure import _trim_text\n",
        encoding="utf-8",
    )
    (
        tmp_path / "core" / "state_evidence.py"
    ).write_text(
        "from core.stage_runtime_config import build_stage_runtime_config\n",
        encoding="utf-8",
    )
    (tmp_path / "core" / "artifact_validator.py").write_text("VALUE = 1\n", encoding="utf-8")
    (tmp_path / "core" / "codex_run_layout.py").write_text("VALUE = 1\n", encoding="utf-8")
    (tmp_path / "core" / "stage_runtime_config.py").write_text("VALUE = 2\n", encoding="utf-8")
    (tmp_path / "core" / "experiment_stage_contracts.py").write_text("VALUE = 3\n", encoding="utf-8")
    (tmp_path / "core" / "experiment_artifact_contracts.py").write_text("VALUE = 4\n", encoding="utf-8")
    (tmp_path / "core" / "cache").mkdir()
    (tmp_path / "core" / "cache" / "session.json").write_text("{}", encoding="utf-8")
    (tmp_path / "core" / ".cache").mkdir()
    (tmp_path / "core" / ".cache" / "state.json").write_text("{}", encoding="utf-8")
    (tmp_path / "core" / "multimodal_writeup").mkdir()
    (tmp_path / "core" / "multimodal_writeup" / "draft.tex").write_text(
        "noise\n",
        encoding="utf-8",
    )
    (tmp_path / "resources").mkdir()
    (tmp_path / "resources" / "experiment_validation_codex_cli_migration_blueprint.md").write_text(
        "# ev doc\n",
        encoding="utf-8",
    )
    (tmp_path / "resources" / "hypothesis_generation_initial_blueprint.md").write_text(
        "# hypothesis noise\n",
        encoding="utf-8",
    )
    (tmp_path / "resources" / "codex_schemas").mkdir()
    (tmp_path / "resources" / "codex_schemas" / "schema.json").write_text(
        "{}\n",
        encoding="utf-8",
    )
    (tmp_path / "workflows").mkdir()
    (tmp_path / "workflows" / "discovery_loop.py").write_text(
        "print('noise')\n",
        encoding="utf-8",
    )
    (tmp_path / "main.py").write_text("print('main')\n", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("experiment: {}\n", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("rules\n", encoding="utf-8")
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "should_not_copy.txt").write_text("no\n", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=1\n", encoding="utf-8")

    manifest = build_workspace_copy(
        run_id="run-1",
        role="executor",
        project_root=tmp_path,
        executor_session_index=1,
        executor_attempt_index=1,
    )

    workspace_copy_dir = Path(manifest["workspace_copy_dir"])
    assert workspace_copy_dir.exists()
    assert (workspace_copy_dir / "core" / "atomic_persistence.py").exists()
    assert (workspace_copy_dir / "core" / "ai4s_dataset_registry.py").exists()
    assert (workspace_copy_dir / "core" / "dataset_selector.py").exists()
    assert (workspace_copy_dir / "core" / "benchmark_stage_artifacts.py").exists()
    assert (workspace_copy_dir / "core" / "experiment_final_closure.py").exists()
    assert (workspace_copy_dir / "core" / "experiment_materials.py").exists()
    assert (workspace_copy_dir / "core" / "state_evidence.py").exists()
    assert (workspace_copy_dir / "core" / "artifact_validator.py").exists()
    assert (workspace_copy_dir / "core" / "stage_runtime_config.py").exists()
    assert not (workspace_copy_dir / "agents").exists()
    assert not (workspace_copy_dir / "core" / "multimodal_writeup" / "draft.tex").exists()
    assert (
        workspace_copy_dir
        / "resources"
        / "experiment_validation_codex_cli_migration_blueprint.md"
    ).exists()
    assert not (
        workspace_copy_dir
        / "resources"
        / "hypothesis_generation_initial_blueprint.md"
    ).exists()
    assert (workspace_copy_dir / "resources" / "codex_schemas" / "schema.json").exists()
    assert not (workspace_copy_dir / "workflows" / "discovery_loop.py").exists()
    assert not (workspace_copy_dir / "main.py").exists()
    assert (workspace_copy_dir / "config.yaml").exists()
    assert (workspace_copy_dir / "AGENTS.md").exists()
    assert (workspace_copy_dir / "results").is_dir()
    assert (workspace_copy_dir / "experiment_results").is_dir()
    assert (workspace_copy_dir / "ai4s_datasets").is_dir()
    assert not (workspace_copy_dir / "core" / "cache" / "session.json").exists()
    assert not (workspace_copy_dir / "core" / ".cache" / "state.json").exists()
    assert not (workspace_copy_dir / "results" / "should_not_copy.txt").exists()
    assert not (workspace_copy_dir / ".env").exists()

    workspace_manifest_path = Path(manifest["workspace_manifest_path"])
    assert workspace_manifest_path.exists()
    assert "core/atomic_persistence.py" in manifest["copied_sources"]
    assert "core/benchmark_stage_artifacts.py" in manifest["copied_sources"]
    assert "core/experiment_materials.py" in manifest["copied_sources"]
    assert "core/state_evidence.py" in manifest["copied_sources"]
    assert "core/artifact_validator.py" in manifest["copied_sources"]
    assert "core/stage_runtime_config.py" in manifest["copied_sources"]
    assert manifest["created_placeholder_dirs"] == [
        "results",
        "experiment_results",
        "ai4s_datasets",
    ]


def test_workspace_copy_manifest_uses_role_specific_workspace_dir(tmp_path):
    (tmp_path / "core").mkdir()
    (tmp_path / "resources").mkdir()
    (tmp_path / "core" / "artifact_validator.py").write_text("VALUE = 1\n", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("experiment: {}\n", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("rules\n", encoding="utf-8")

    manifest = build_workspace_copy_manifest(
        run_id="run-2",
        role="reviewer",
        project_root=tmp_path,
        reviewer_round_index=2,
    )

    assert manifest["role"] == "reviewer"
    assert manifest["workspace_copy_dir"].endswith(
        "experiment_results\\codex_runs\\run-2\\reviewer\\round_02\\workspace_copy"
    ) or manifest["workspace_copy_dir"].endswith(
        "experiment_results/codex_runs/run-2/reviewer/round_02/workspace_copy"
    )
    assert manifest["bind_mount_placeholder_dirs"] == [
        "results",
        "experiment_results",
        "ai4s_datasets",
    ]
