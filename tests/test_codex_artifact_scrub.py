import json
from pathlib import Path

from core.codex_artifact_scrub import (
    build_codex_artifact_scrub_plan_markdown,
    inventory_codex_artifact_exposure,
    redact_run_local_auth_json_file,
    redact_run_local_auth_json_text,
    redact_run_local_config_toml_file,
    redact_run_local_config_toml_text,
    scrub_host_visible_summary_file,
    scrub_host_visible_summary_text,
)


def test_inventory_codex_artifact_exposure_classifies_host_visible_and_run_local_files(
    tmp_path,
):
    run_root = (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / "run-1"
    )
    probe_root = (
        tmp_path
        / "experiment_results"
        / "test_probes"
        / "probe-1"
        / "workspace"
        / "codex_home"
    )
    run_root.mkdir(parents=True, exist_ok=True)
    (run_root / "run_summary.json").write_text(
        json.dumps(
            {
                "docker_result": {
                    "command": [
                        "-e",
                        "OPENAI_API_KEY=demo-key",
                        "-e",
                        "OPENAI_BASE_URL=https://right.codes/codex/v1",
                    ]
                }
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (run_root / "host_run_status.json").write_text(
        json.dumps({"status": "completed"}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    auth_dir = run_root / "executor" / "session_01" / "codex_home"
    auth_dir.mkdir(parents=True, exist_ok=True)
    (auth_dir / "auth.json").write_text(
        json.dumps({"OPENAI_API_KEY": "demo-key"}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    (auth_dir / "config.toml").write_text(
        'base_url = "https://right.codes/codex/v1"\n',
        encoding="utf-8",
    )
    probe_root.mkdir(parents=True, exist_ok=True)
    (probe_root / "auth.json").write_text(
        json.dumps({"OPENAI_API_KEY": "probe-key"}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    (probe_root / "config.toml").write_text(
        'base_url = "https://right.codes/codex/v1"\n',
        encoding="utf-8",
    )

    inventory = inventory_codex_artifact_exposure(project_root=tmp_path)

    assert inventory["counts"]["host_visible_run_summaries"] == 1
    assert inventory["counts"]["host_visible_host_statuses"] == 0
    assert inventory["counts"]["run_local_auth_json"] == 1
    assert inventory["counts"]["run_local_config_toml"] == 1
    assert inventory["counts"]["probe_artifacts"] == 2
    assert inventory["total_exposed_files"] == 5


def test_inventory_codex_artifact_exposure_ignores_redacted_host_visible_summary(
    tmp_path,
):
    run_root = (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / "run-1"
    )
    run_root.mkdir(parents=True, exist_ok=True)
    (run_root / "run_summary.json").write_text(
        json.dumps(
            {
                "docker_result": {
                    "command": [
                        "-e",
                        "OPENAI_API_KEY=<redacted>",
                        "-e",
                        "OPENAI_BASE_URL=<redacted>",
                    ]
                },
                "codex_cli_plan": {
                    "container_env": {
                        "OPENAI_API_KEY": "<redacted>",
                        "OPENAI_BASE_URL": "<redacted>",
                    }
                },
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    inventory = inventory_codex_artifact_exposure(project_root=tmp_path)

    assert inventory["counts"]["host_visible_run_summaries"] == 0
    assert inventory["total_exposed_files"] == 0


def test_inventory_codex_artifact_exposure_ignores_redacted_run_local_auth_json(
    tmp_path,
):
    auth_path = (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / "run-1"
        / "executor"
        / "session_01"
        / "codex_home"
        / "auth.json"
    )
    auth_path.parent.mkdir(parents=True, exist_ok=True)
    auth_path.write_text(
        json.dumps({"OPENAI_API_KEY": "<redacted>"}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )

    inventory = inventory_codex_artifact_exposure(project_root=tmp_path)

    assert inventory["counts"]["run_local_auth_json"] == 0
    assert inventory["total_exposed_files"] == 0


def test_inventory_codex_artifact_exposure_ignores_redacted_run_local_config_toml(
    tmp_path,
):
    config_path = (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / "run-1"
        / "executor"
        / "session_01"
        / "codex_home"
        / "config.toml"
    )
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        'base_url = "<redacted>"\n',
        encoding="utf-8",
    )

    inventory = inventory_codex_artifact_exposure(project_root=tmp_path)

    assert inventory["counts"]["run_local_config_toml"] == 0
    assert inventory["total_exposed_files"] == 0


def test_build_codex_artifact_scrub_plan_markdown_lists_recommended_actions():
    inventory = {
        "counts": {
            "host_visible_run_summaries": 1,
            "host_visible_host_statuses": 0,
            "run_local_auth_json": 1,
            "run_local_config_toml": 1,
            "probe_artifacts": 1,
        },
        "total_exposed_files": 4,
        "categories": {
            "host_visible_run_summaries": [
                {
                    "path": "experiment_results/codex_runs/run-1/run_summary.json",
                    "recommended_action": "scrub_host_visible_summary_in_place",
                }
            ],
            "host_visible_host_statuses": [],
            "run_local_auth_json": [
                {
                    "path": "experiment_results/codex_runs/run-1/executor/session_01/codex_home/auth.json",
                    "recommended_action": "redact_run_local_auth_json",
                }
            ],
            "run_local_config_toml": [
                {
                    "path": "experiment_results/codex_runs/run-1/executor/session_01/codex_home/config.toml",
                    "recommended_action": "redact_run_local_config_toml",
                }
            ],
            "probe_artifacts": [
                {
                    "path": "experiment_results/test_probes/probe-1/workspace/codex_home/auth.json",
                    "recommended_action": "redact_run_local_auth_json",
                }
            ],
        },
    }

    markdown = build_codex_artifact_scrub_plan_markdown(inventory)

    assert "Host-Visible Run Summaries" in markdown
    assert "scrub_host_visible_summary_in_place" in markdown
    assert "redact_run_local_auth_json" in markdown
    assert "redact_run_local_config_toml" in markdown
    assert "Total targeted files: `4`" in markdown


def test_scrub_host_visible_summary_text_redacts_sensitive_command_and_env_values():
    original = """
{
  "docker_result": {
    "command": ["-e", "OPENAI_API_KEY=sk-secret", "-e", "OPENAI_BASE_URL=https://right.codes/codex/v1"]
  },
  "codex_cli_plan": {
    "container_env": {
      "OPENAI_API_KEY": "sk-secret",
      "OPENAI_BASE_URL": "https://right.codes/codex/v1",
      "CODEX_HOME": "/workspace/project/codex_home"
    }
  }
}
""".strip()

    scrubbed = scrub_host_visible_summary_text(original)

    assert "sk-secret" not in scrubbed
    assert "https://right.codes/codex/v1" not in scrubbed
    assert "OPENAI_API_KEY=<redacted>" in scrubbed
    assert "OPENAI_BASE_URL=<redacted>" in scrubbed
    assert '"OPENAI_API_KEY": "<redacted>"' in scrubbed
    assert '"OPENAI_BASE_URL": "<redacted>"' in scrubbed
    assert '"CODEX_HOME": "/workspace/project/codex_home"' in scrubbed


def test_scrub_host_visible_summary_file_rewrites_file_in_place(tmp_path):
    target = tmp_path / "run_summary.json"
    target.write_text(
        '{"command":["OPENAI_BASE_URL=https://right.codes/codex/v1"],"container_env":{"OPENAI_API_KEY":"sk-secret"}}',
        encoding="utf-8",
    )

    changed = scrub_host_visible_summary_file(target)
    scrubbed = target.read_text(encoding="utf-8")

    assert changed is True
    assert "sk-secret" not in scrubbed
    assert "https://right.codes/codex/v1" not in scrubbed
    assert "<redacted>" in scrubbed


def test_redact_run_local_auth_json_text_redacts_api_key_value():
    original = json.dumps({"OPENAI_API_KEY": "sk-secret"}, ensure_ascii=False)

    redacted = redact_run_local_auth_json_text(original)

    assert "sk-secret" not in redacted
    assert '"OPENAI_API_KEY": "<redacted>"' in redacted


def test_redact_run_local_auth_json_file_rewrites_file_in_place(tmp_path):
    target = tmp_path / "auth.json"
    target.write_text(
        json.dumps({"OPENAI_API_KEY": "sk-secret"}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )

    changed = redact_run_local_auth_json_file(target)
    redacted = target.read_text(encoding="utf-8")

    assert changed is True
    assert "sk-secret" not in redacted
    assert '"OPENAI_API_KEY": "<redacted>"' in redacted


def test_redact_run_local_config_toml_text_redacts_base_url_value_only():
    original = (
        'model = "gpt-5.4"\n'
        'base_url = "https://right.codes/codex/v1"\n'
        'requires_openai_auth = true\n'
    )

    redacted = redact_run_local_config_toml_text(original)

    assert "https://right.codes/codex/v1" not in redacted
    assert 'base_url = "<redacted>"' in redacted
    assert 'model = "gpt-5.4"' in redacted
    assert "requires_openai_auth = true" in redacted


def test_redact_run_local_config_toml_file_rewrites_file_in_place(tmp_path):
    target = tmp_path / "config.toml"
    target.write_text(
        'base_url = "https://right.codes/codex/v1"\n',
        encoding="utf-8",
    )

    changed = redact_run_local_config_toml_file(target)
    redacted = target.read_text(encoding="utf-8")

    assert changed is True
    assert "https://right.codes/codex/v1" not in redacted
    assert 'base_url = "<redacted>"' in redacted
