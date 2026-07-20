import json
import shutil
import subprocess
import sys
from pathlib import Path

from core.codex_cli_runner import CodexCliRunner
from core.codex_schema_registry import (
    build_executor_output_schema_path,
    load_json_schema,
    build_reviewer_output_schema_path,
)


def _build_valid_executor_payload() -> dict:
    return {
        "schema_version": "codex_executor_output_v1",
        "stage_name": "stage1_basic_validation",
        "artifact_scope_id": "demo_scope",
        "execution_status": "completed",
        "summary": "Implemented stage1.",
        "files_changed": ["results/demo_scope/stage1/generated/run.py"],
        "commands_run": ["python run.py"],
        "artifacts": {
            "metrics_json": "/workspace/project/results/demo_scope/metrics.json",
            "dataset_manifest_json": "/workspace/project/results/demo_scope/dataset_manifest.json",
            "run_manifest_json": "/workspace/project/results/demo_scope/run_manifest.json",
            "report_md": "/workspace/project/results/demo_scope/report.md",
        },
        "metrics_observed": {},
        "dataset_provenance": {},
        "limitations": [],
        "requires_repair": False,
        "recommended_next_action": "host_validate_artifacts",
        "hypothesis_update_proposal": {
            "status": "no_change",
            "proposed_text": "No hypothesis update proposed.",
            "change_summary": "No change proposed in this attempt.",
            "rationale": "Current evidence does not justify a refined hypothesis proposal.",
        },
    }


def _write_fake_codex_script(path: Path) -> None:
    path.write_text(
        """
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
mode = args[0] if args else ""
assert mode == "exec"
final_output = ""
schema_path = ""
working_dir = ""
emit_json = False
for idx, item in enumerate(args):
    if item == "--cd":
        working_dir = args[idx + 1]
    elif item == "--output-schema":
        schema_path = args[idx + 1]
    elif item == "-o":
        final_output = args[idx + 1]
    elif item == "--json":
        emit_json = True

Path(working_dir).mkdir(parents=True, exist_ok=True)
payload_mode = os.environ.get("FAKE_CODEX_PAYLOAD_MODE", "executor_valid")
if payload_mode == "executor_invalid":
    payload = {
        "schema_version": "codex_executor_output_v1",
        "stage_name": "stage1_basic_validation"
    }
elif payload_mode == "reviewer_valid":
    payload = {
        "schema_version": "codex_reviewer_output_v1",
        "stage_name": "stage2_real_dataset_validation",
        "verdict": "revise",
        "summary": "Needs changes.",
        "reasons": ["issue"],
        "blocking_issues": ["issue"],
        "required_changes": ["change"],
        "evidence_paths": ["/workspace/project/results/demo_scope/stage2/generated/run.py"],
        "review_attempt": 1,
        "review_limit_reached": False,
        "inspected_artifacts": ["run_manifest_json"],
        "hypothesis_faithfulness": {"status": "blocked", "reason": "missing path"},
        "stage_fit": {"status": "blocked", "reason": "not enough evidence"},
        "limitations": []
    }
elif payload_mode == "executor_timeout_stream":
    payload = {
        "schema_version": "codex_executor_output_v1",
        "stage_name": "stage1_basic_validation",
        "artifact_scope_id": "demo_scope",
        "execution_status": "completed",
        "summary": "Implemented stage1.",
        "files_changed": ["results/demo_scope/stage1/generated/run.py"],
        "commands_run": ["python run.py"],
        "artifacts": {
            "metrics_json": "/workspace/project/results/demo_scope/metrics.json",
            "dataset_manifest_json": "/workspace/project/results/demo_scope/dataset_manifest.json",
            "run_manifest_json": "/workspace/project/results/demo_scope/run_manifest.json",
            "report_md": "/workspace/project/results/demo_scope/report.md"
        },
        "metrics_observed": {},
        "dataset_provenance": {},
        "limitations": [],
        "requires_repair": False,
        "recommended_next_action": "host_validate_artifacts",
        "hypothesis_update_proposal": {
            "status": "no_change",
            "proposed_text": "No hypothesis update proposed.",
            "change_summary": "No change proposed in this attempt.",
            "rationale": "Current evidence does not justify a refined hypothesis proposal."
        }
    }
    if emit_json:
        print(json.dumps({
            "type": "item.completed",
            "item": {
                "id": "item_0",
                "type": "assistant_message",
                "aggregated_output": json.dumps(payload, ensure_ascii=False)
            }
        }))
        sys.stdout.flush()
    import time
    time.sleep(5)
    sys.exit(0)
else:
    payload = {
        "schema_version": "codex_executor_output_v1",
        "stage_name": "stage1_basic_validation",
        "artifact_scope_id": "demo_scope",
        "execution_status": "completed",
        "summary": "Implemented stage1.",
        "files_changed": ["results/demo_scope/stage1/generated/run.py"],
        "commands_run": ["python run.py"],
        "artifacts": {
            "metrics_json": "/workspace/project/results/demo_scope/metrics.json",
            "dataset_manifest_json": "/workspace/project/results/demo_scope/dataset_manifest.json",
            "run_manifest_json": "/workspace/project/results/demo_scope/run_manifest.json",
            "report_md": "/workspace/project/results/demo_scope/report.md"
        },
        "metrics_observed": {},
        "dataset_provenance": {},
        "limitations": [],
        "requires_repair": False,
        "recommended_next_action": "host_validate_artifacts",
        "hypothesis_update_proposal": {
            "status": "no_change",
            "proposed_text": "No hypothesis update proposed.",
            "change_summary": "No change proposed in this attempt.",
            "rationale": "Current evidence does not justify a refined hypothesis proposal."
        }
    }

Path(final_output).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
if emit_json:
    print(json.dumps({"event": "started"}))
    print(json.dumps({"event": "completed"}))
sys.exit(0)
""".strip(),
        encoding="utf-8",
    )


def test_codex_cli_runner_build_exec_command_uses_expected_flags(tmp_path):
    fake_codex = tmp_path / "fake_codex.py"
    _write_fake_codex_script(fake_codex)
    runner = CodexCliRunner(binary_parts=[sys.executable, str(fake_codex)])

    command = runner.build_exec_command(
        working_dir=tmp_path / "workspace",
        output_schema_path=build_executor_output_schema_path(),
        final_output_path=tmp_path / "final_message.json",
        model="gpt-5.4",
        extra_args=["--foo", "bar"],
    )

    assert command[:3] == [sys.executable, str(fake_codex), "exec"]
    assert "--cd" in command
    assert "--sandbox" in command
    assert "--full-auto" in command
    assert "--model" in command
    assert "gpt-5.4" in command
    assert "--skip-git-repo-check" in command
    assert "--output-schema" in command
    assert "--json" in command
    assert "-o" in command
    assert command[-1] == "-"
    assert "--foo" in command


def test_codex_cli_runner_build_exec_command_allows_schema_less_json_output(tmp_path):
    fake_codex = tmp_path / "fake_codex.py"
    _write_fake_codex_script(fake_codex)
    runner = CodexCliRunner(binary_parts=[sys.executable, str(fake_codex)])

    command = runner.build_exec_command(
        working_dir=tmp_path / "workspace",
        output_schema_path=None,
        final_output_path=tmp_path / "final_message.json",
        model="gpt-5.4",
    )

    assert "--output-schema" not in command
    assert "--json" in command
    assert "-o" in command
    assert command[-1] == "-"
    assert "gpt-5.4" in command


def test_codex_cli_runner_build_exec_command_accepts_config_overrides(tmp_path):
    fake_codex = tmp_path / "fake_codex.py"
    _write_fake_codex_script(fake_codex)
    runner = CodexCliRunner(binary_parts=[sys.executable, str(fake_codex)])

    command = runner.build_exec_command(
        working_dir=tmp_path / "workspace",
        output_schema_path=build_executor_output_schema_path(),
        final_output_path=tmp_path / "final_message.json",
        config_overrides={
            "model_providers.rightcode.wire_api": "chat",
        },
    )

    config_index = command.index("-c")
    assert command[config_index + 1] == 'model_providers.rightcode.wire_api="chat"'


def test_codex_cli_runner_build_exec_command_uses_dangerous_bypass_for_danger_full_access(
    tmp_path,
):
    fake_codex = tmp_path / "fake_codex.py"
    _write_fake_codex_script(fake_codex)
    runner = CodexCliRunner(binary_parts=[sys.executable, str(fake_codex)])

    command = runner.build_exec_command(
        working_dir=tmp_path / "workspace",
        output_schema_path=build_executor_output_schema_path(),
        final_output_path=tmp_path / "final_message.json",
        sandbox="danger-full-access",
    )

    assert "--dangerously-bypass-approvals-and-sandbox" in command
    assert "--sandbox" not in command
    assert "--full-auto" not in command


def test_codex_cli_runner_run_exec_validates_executor_output_and_persists_streams(
    tmp_path,
    monkeypatch,
):
    fake_codex = tmp_path / "fake_codex.py"
    _write_fake_codex_script(fake_codex)
    runner = CodexCliRunner(binary_parts=[sys.executable, str(fake_codex)])

    events_path = tmp_path / "events.jsonl"
    stdout_path = tmp_path / "stdout.txt"
    stderr_path = tmp_path / "stderr.txt"
    parsed_output_path = tmp_path / "parsed_output.json"
    final_output_path = tmp_path / "final_message.json"

    monkeypatch.setenv("FAKE_CODEX_PAYLOAD_MODE", "executor_valid")

    result = runner.run_exec(
        prompt="run the experiment",
        working_dir=tmp_path / "workspace",
        output_schema_path=build_executor_output_schema_path(),
        final_output_path=final_output_path,
        events_output_path=events_path,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
        parsed_output_path=parsed_output_path,
        timeout_seconds=30,
    )

    assert result["exit_code"] == 0
    assert result["timed_out"] is False
    assert result["schema_valid"] is True
    assert result["execution_status"] == "completed"
    assert final_output_path.exists()
    assert events_path.exists()
    assert stdout_path.exists()
    assert stderr_path.exists()
    assert parsed_output_path.exists()
    parsed_payload = json.loads(parsed_output_path.read_text(encoding="utf-8"))
    assert parsed_payload["schema_version"] == "codex_executor_output_v1"
    assert '"event": "started"' in events_path.read_text(encoding="utf-8")


def test_codex_cli_runner_rejects_invalid_executor_schema_output(tmp_path, monkeypatch):
    fake_codex = tmp_path / "fake_codex.py"
    _write_fake_codex_script(fake_codex)
    runner = CodexCliRunner(binary_parts=[sys.executable, str(fake_codex)])

    monkeypatch.setenv("FAKE_CODEX_PAYLOAD_MODE", "executor_invalid")

    result = runner.run_exec(
        prompt="run invalid output",
        working_dir=tmp_path / "workspace",
        output_schema_path=build_executor_output_schema_path(),
        final_output_path=tmp_path / "final_message.json",
        timeout_seconds=30,
    )

    assert result["exit_code"] == 0
    assert result["schema_valid"] is False
    assert result["execution_status"] == "schema_invalid"
    assert result["validation_error"]


def test_codex_cli_runner_accepts_reviewer_schema_output(tmp_path, monkeypatch):
    fake_codex = tmp_path / "fake_codex.py"
    _write_fake_codex_script(fake_codex)
    runner = CodexCliRunner(binary_parts=[sys.executable, str(fake_codex)])

    monkeypatch.setenv("FAKE_CODEX_PAYLOAD_MODE", "reviewer_valid")

    result = runner.run_exec(
        prompt="review the implementation",
        working_dir=tmp_path / "workspace",
        output_schema_path=build_reviewer_output_schema_path(),
        final_output_path=tmp_path / "reviewer_final.json",
        timeout_seconds=30,
    )

    assert result["exit_code"] == 0
    assert result["schema_valid"] is True
    assert result["execution_status"] == "completed"


def test_codex_cli_runner_validate_existing_output_treats_empty_file_as_missing(
    tmp_path,
):
    runner = CodexCliRunner(binary_parts=["codex"])
    final_output_path = tmp_path / "final_message.json"
    parsed_output_path = tmp_path / "parsed_output.json"
    final_output_path.write_text("", encoding="utf-8")

    result = runner.validate_existing_output(
        output_schema_path=build_executor_output_schema_path(),
        final_output_path=final_output_path,
        parsed_output_path=parsed_output_path,
    )

    assert result["schema_valid"] is False
    assert result["final_output_present"] is True
    assert result["final_output_empty"] is True
    assert result["validation_error"] == "final_output_missing"
    assert result["execution_status"] == "failed"
    assert not parsed_output_path.exists()


def test_codex_cli_runner_validate_existing_output_accepts_schema_less_json_object(
    tmp_path,
):
    runner = CodexCliRunner(binary_parts=["codex"])
    final_output_path = tmp_path / "final_message.json"
    parsed_output_path = tmp_path / "parsed_output.json"
    final_output_path.write_text(
        json.dumps({"ok": True, "message": "schema-less json object"}),
        encoding="utf-8",
    )

    result = runner.validate_existing_output(
        output_schema_path=None,
        final_output_path=final_output_path,
        parsed_output_path=parsed_output_path,
    )

    assert result["schema_valid"] is True
    assert result["execution_status"] == "completed"
    assert result["validation_error"] == ""
    assert parsed_output_path.exists()


def test_codex_cli_runner_validate_existing_output_rejects_schema_less_non_object_json(
    tmp_path,
):
    runner = CodexCliRunner(binary_parts=["codex"])
    final_output_path = tmp_path / "final_message.json"
    parsed_output_path = tmp_path / "parsed_output.json"
    final_output_path.write_text(json.dumps(["not", "an", "object"]), encoding="utf-8")

    result = runner.validate_existing_output(
        output_schema_path=None,
        final_output_path=final_output_path,
        parsed_output_path=parsed_output_path,
    )

    assert result["schema_valid"] is False
    assert result["execution_status"] == "schema_invalid"
    assert result["validation_error"] == "final_output_not_json_object"
    assert not parsed_output_path.exists()


def test_codex_cli_runner_validate_existing_output_does_not_parse_schema_invalid_json(
    tmp_path,
):
    runner = CodexCliRunner(binary_parts=["codex"])
    final_output_path = tmp_path / "final_message.json"
    parsed_output_path = tmp_path / "parsed_output.json"
    final_output_path.write_text(
        json.dumps(
            {
                "input_tokens": 0,
                "cached_input_tokens": 0,
                "output_tokens": 0,
                "reasoning_output_tokens": 0,
            }
        ),
        encoding="utf-8",
    )

    result = runner.validate_existing_output(
        output_schema_path=build_executor_output_schema_path(),
        final_output_path=final_output_path,
        parsed_output_path=parsed_output_path,
    )

    assert result["schema_valid"] is False
    assert result["execution_status"] == "schema_invalid"
    assert not parsed_output_path.exists()


def test_codex_cli_runner_recovers_schema_valid_output_from_event_stream(
    tmp_path,
):
    runner = CodexCliRunner(binary_parts=["codex"])
    payload = _build_valid_executor_payload()
    events_path = tmp_path / "events.jsonl"
    final_output_path = tmp_path / "final_message.json"
    parsed_output_path = tmp_path / "parsed_output.json"
    events_path.write_text(
        json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_1",
                    "type": "assistant_message",
                    "aggregated_output": json.dumps(payload, ensure_ascii=False),
                },
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    result = runner.recover_output_from_streams(
        output_schema_path=build_executor_output_schema_path(),
        final_output_path=final_output_path,
        parsed_output_path=parsed_output_path,
        events_output_path=events_path,
    )

    assert result["recovered"] is True
    assert result["schema_valid"] is True
    assert result["execution_status"] == "completed"
    assert "events_output_path:" in result["recovery_source"]
    assert final_output_path.exists()
    assert parsed_output_path.exists()
    parsed_payload = json.loads(parsed_output_path.read_text(encoding="utf-8"))
    assert parsed_payload["artifact_scope_id"] == "demo_scope"


def test_codex_cli_runner_recovery_ignores_usage_only_event_when_schema_required(
    tmp_path,
):
    runner = CodexCliRunner(binary_parts=["codex"])
    events_path = tmp_path / "events.jsonl"
    final_output_path = tmp_path / "final_message.json"
    parsed_output_path = tmp_path / "parsed_output.json"
    events_path.write_text(
        json.dumps({"type": "thread.started", "thread_id": "thread_1"})
        + "\n"
        + json.dumps({"type": "turn.started"})
        + "\n"
        + json.dumps(
            {
                "type": "turn.completed",
                "usage": {
                    "input_tokens": 0,
                    "cached_input_tokens": 0,
                    "output_tokens": 0,
                    "reasoning_output_tokens": 0,
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )

    result = runner.recover_output_from_streams(
        output_schema_path=build_executor_output_schema_path(),
        final_output_path=final_output_path,
        parsed_output_path=parsed_output_path,
        events_output_path=events_path,
    )

    assert result["recovered"] is False
    assert result["schema_valid"] is False
    assert result["validation_error"] == "final_output_missing"
    assert not final_output_path.exists()
    assert not parsed_output_path.exists()


def test_codex_cli_runner_schema_less_recovery_ignores_event_metadata(
    tmp_path,
):
    runner = CodexCliRunner(binary_parts=["codex"])
    events_path = tmp_path / "events.jsonl"
    final_output_path = tmp_path / "final_message.json"
    parsed_output_path = tmp_path / "parsed_output.json"
    events_path.write_text(
        json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_1",
                    "type": "command_execution",
                    "aggregated_output": json.dumps({"not_business_output": True}),
                    "exit_code": 0,
                    "status": "completed",
                },
            }
        )
        + "\n"
        + json.dumps(
            {
                "type": "turn.completed",
                "usage": {
                    "input_tokens": 0,
                    "cached_input_tokens": 0,
                    "output_tokens": 0,
                    "reasoning_output_tokens": 0,
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )

    result = runner.recover_output_from_streams(
        output_schema_path=None,
        final_output_path=final_output_path,
        parsed_output_path=parsed_output_path,
        events_output_path=events_path,
    )

    assert result["recovered"] is False
    assert result["schema_valid"] is False
    assert result["validation_error"] == "final_output_missing"
    assert not final_output_path.exists()
    assert not parsed_output_path.exists()


def test_codex_cli_runner_schema_less_recovery_accepts_assistant_json_event(
    tmp_path,
):
    runner = CodexCliRunner(binary_parts=["codex"])
    payload = {"ok": True, "message": "schema-less business output"}
    events_path = tmp_path / "events.jsonl"
    final_output_path = tmp_path / "final_message.json"
    parsed_output_path = tmp_path / "parsed_output.json"
    events_path.write_text(
        json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_1",
                    "type": "assistant_message",
                    "aggregated_output": json.dumps(payload),
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )

    result = runner.recover_output_from_streams(
        output_schema_path=None,
        final_output_path=final_output_path,
        parsed_output_path=parsed_output_path,
        events_output_path=events_path,
    )

    assert result["recovered"] is True
    assert result["schema_valid"] is True
    assert result["execution_status"] == "completed"
    assert json.loads(parsed_output_path.read_text(encoding="utf-8")) == payload


def test_codex_cli_runner_run_exec_recovers_timeout_output_from_event_stream(
    tmp_path,
    monkeypatch,
):
    fake_codex = tmp_path / "fake_codex.py"
    _write_fake_codex_script(fake_codex)
    runner = CodexCliRunner(binary_parts=[sys.executable, str(fake_codex)])

    events_path = tmp_path / "events.jsonl"
    stdout_path = tmp_path / "stdout.txt"
    stderr_path = tmp_path / "stderr.txt"
    parsed_output_path = tmp_path / "parsed_output.json"
    final_output_path = tmp_path / "final_message.json"

    monkeypatch.setenv("FAKE_CODEX_PAYLOAD_MODE", "executor_timeout_stream")

    result = runner.run_exec(
        prompt="recover the delayed result",
        working_dir=tmp_path / "workspace",
        output_schema_path=build_executor_output_schema_path(),
        final_output_path=final_output_path,
        events_output_path=events_path,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
        parsed_output_path=parsed_output_path,
        timeout_seconds=1,
    )

    assert result["timed_out"] is True
    assert result["schema_valid"] is True
    assert result["recovered"] is True
    assert result["execution_status"] == "completed"
    assert final_output_path.exists()
    assert parsed_output_path.exists()


def test_codex_cli_runner_reports_upstream_502_instead_of_final_output_missing(
    tmp_path,
    monkeypatch,
):
    runner = CodexCliRunner(binary_parts=["codex"])
    events_path = tmp_path / "events.jsonl"
    stdout_path = tmp_path / "stdout.txt"
    stderr_path = tmp_path / "stderr.txt"
    final_output_path = tmp_path / "final_message.json"

    class _Completed:
        returncode = 1
        stdout = "\n".join(
            [
                json.dumps(
                    {
                        "type": "error",
                        "message": (
                            "Reconnecting... 1/5 (unexpected status 502 Bad Gateway: "
                            "Upstream access forbidden, please contact administrator, "
                            "url: https://www.findcg.com/responses, request id: abc)"
                        ),
                    }
                ),
                json.dumps(
                    {
                        "type": "turn.failed",
                        "error": {
                            "message": (
                                "unexpected status 502 Bad Gateway: Upstream service "
                                "temporarily unavailable, url: https://www.findcg.com/responses, "
                                "request id: def"
                            )
                        },
                    }
                ),
            ]
        )
        stderr = "warning: unrelated stderr line"

    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: _Completed())
    monkeypatch.setattr(
        runner,
        "_prepare_working_dir_for_command",
        lambda working_dir_path: (working_dir_path, ""),
    )

    result = runner.run_exec(
        prompt="generate output",
        working_dir=tmp_path / "workspace",
        output_schema_path=build_executor_output_schema_path(),
        final_output_path=final_output_path,
        events_output_path=events_path,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
        timeout_seconds=30,
    )

    assert result["schema_valid"] is False
    assert result["final_output_present"] is False
    assert result["validation_error"].startswith("codex_upstream_unavailable:")
    assert result["backend_failure_reason"].startswith("codex_upstream_unavailable:")
    assert "findcg.com/responses" in result["events_failure_excerpt"]
    assert result["stderr_excerpt"] == "warning: unrelated stderr line"


def test_codex_cli_runner_prefers_sandbox_bin_when_codex_resolves_to_windowsapps(
    tmp_path,
    monkeypatch,
):
    sandbox_bin = tmp_path / ".codex" / ".sandbox-bin"
    sandbox_bin.mkdir(parents=True)
    sandbox_codex = sandbox_bin / "codex.exe"
    sandbox_codex.write_text("", encoding="utf-8")

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(
        shutil,
        "which",
        lambda command: (
            "C:/Program Files/WindowsApps/OpenAI.Codex_26.506.3484.0_x64__2p2nqsd0c76g0/app/resources/codex.exe"
            if command == "codex"
            else None
        ),
    )

    runner = CodexCliRunner(binary_parts=["codex"])
    command = runner.build_exec_command(
        working_dir=tmp_path / "workspace",
        output_schema_path=build_executor_output_schema_path(),
        final_output_path=tmp_path / "final_message.json",
    )

    assert command[0] == str(sandbox_codex)


def test_codex_cli_runner_prepares_ascii_subst_working_dir_for_non_ascii_windows_path(
    tmp_path,
    monkeypatch,
):
    runner = CodexCliRunner(binary_parts=["codex"])
    non_ascii_working_dir = tmp_path / "副本"
    non_ascii_working_dir.mkdir()

    monkeypatch.setattr(
        runner,
        "_create_windows_subst_alias",
        lambda target: "R:",
    )

    command_working_dir, subst_drive = runner._prepare_working_dir_for_command(
        non_ascii_working_dir
    )

    assert str(command_working_dir) == "R:\\"
    assert subst_drive == "R:"


def test_codex_cli_runner_run_exec_uses_utf8_stdin_encoding(tmp_path, monkeypatch):
    fake_codex = tmp_path / "fake_codex.py"
    _write_fake_codex_script(fake_codex)
    runner = CodexCliRunner(binary_parts=[sys.executable, str(fake_codex)])
    captured: dict[str, object] = {}

    class _Completed:
        returncode = 0
        stdout = ""
        stderr = ""

    def _fake_subprocess_run(*args, **kwargs):
        captured.update(kwargs)
        command = list(args[0])
        output_index = command.index("-o") + 1
        final_output_path = Path(command[output_index])
        final_output_path.write_text(
            json.dumps(
                {
                    "schema_version": "codex_executor_output_v1",
                    "stage_name": "stage1_basic_validation",
                    "artifact_scope_id": "demo_scope",
                    "execution_status": "completed",
                    "summary": "utf8 ok",
                    "files_changed": [],
                    "commands_run": [],
                    "artifacts": {
                        "metrics_json": "/workspace/project/results/demo_scope/metrics.json",
                        "dataset_manifest_json": "/workspace/project/results/demo_scope/dataset_manifest.json",
                        "run_manifest_json": "/workspace/project/results/demo_scope/run_manifest.json",
                        "report_md": "/workspace/project/results/demo_scope/report.md"
                    },
                    "metrics_observed": {},
                    "dataset_provenance": {},
                    "limitations": [],
                    "requires_repair": False,
                    "recommended_next_action": "host_validate_artifacts",
                    "hypothesis_update_proposal": {
                        "status": "no_change",
                        "proposed_text": "No hypothesis update proposed.",
                        "change_summary": "No change proposed in this attempt.",
                        "rationale": "Current evidence does not justify a refined hypothesis proposal."
                    }
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return _Completed()

    monkeypatch.setattr(subprocess, "run", _fake_subprocess_run)
    monkeypatch.setattr(
        runner,
        "_prepare_working_dir_for_command",
        lambda working_dir_path: (working_dir_path, ""),
    )

    final_output_path = tmp_path / "final_message.json"
    runner.run_exec(
        prompt="含中文路径的提示 E:/项目/副本",
        working_dir=tmp_path / "workspace",
        output_schema_path=build_executor_output_schema_path(),
        final_output_path=final_output_path,
        timeout_seconds=30,
    )

    assert captured["encoding"] == "utf-8"


def test_paper_codex_response_schemas_pin_schema_version_as_string_const():
    writer_schema = load_json_schema(
        Path("resources/codex_schemas/paper_codex_writer_output_schema.json")
    )
    reviewer_schema = load_json_schema(
        Path("resources/codex_schemas/paper_codex_reviewer_output_schema.json")
    )

    assert writer_schema["properties"]["schema_version"]["type"] == "string"
    assert writer_schema["properties"]["schema_version"]["const"] == "paper_codex_writer_output_v2"
    assert reviewer_schema["properties"]["schema_version"]["type"] == "string"
    assert reviewer_schema["properties"]["schema_version"]["const"] == "paper_codex_reviewer_output_v1"
