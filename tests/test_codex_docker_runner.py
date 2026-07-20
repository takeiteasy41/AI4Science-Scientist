import json
import subprocess
from pathlib import Path

import core.codex_docker_runner as codex_docker_runner_module
import core.paper_codex_docker as paper_codex_docker_module
from core.codex_docker_runner import CodexDockerRunner


def test_prepare_paper_codex_home_prefers_docker_specific_api_key(tmp_path, monkeypatch):
    host_model_config = {
        "api_key": "host-api-key",
        "model": "gpt-5.6-terra",
        "base_url": "https://example.test/v1",
        "reasoning_effort": "xhigh",
    }
    monkeypatch.setenv("OPENAI_API_KEY_FOR_DOCKER", "docker-only-api-key")
    monkeypatch.setattr(
        paper_codex_docker_module.Config,
        "resolve_model_config",
        lambda _model_name: dict(host_model_config),
    )

    resolved = paper_codex_docker_module.prepare_codex_home(
        codex_home_dir=tmp_path / "docker_codex_home",
        model_name="gpt-5.6-terra",
    )

    assert resolved["api_key"] == "docker-only-api-key"
    assert json.loads(
        (tmp_path / "docker_codex_home" / "auth.json").read_text(encoding="utf-8")
    ) == {"OPENAI_API_KEY": "docker-only-api-key"}
    assert paper_codex_docker_module._build_codex_container_env(resolved)[
        "OPENAI_API_KEY"
    ] == "docker-only-api-key"


def test_codex_docker_runner_build_docker_command_renders_mounts_and_inner_command(
    tmp_path,
):
    runner = CodexDockerRunner(binary_parts=["docker"])
    mount_plan = {
        "mounts": [
            {
                "host_path": str(tmp_path / "workspace_copy"),
                "container_path": "/workspace/project",
                "permission": "read_only",
            },
            {
                "host_path": str(tmp_path / "results"),
                "container_path": "/workspace/project/results",
                "permission": "artifact_scope_subtree_writable",
            },
        ]
    }

    command = runner.build_docker_command(
        image="ai4s-codex-executor:latest",
        mount_plan=mount_plan,
        inner_command=["codex", "exec", "--json"],
        keep_stdin_open=True,
        env={"OPENAI_API_KEY": "demo"},
    )

    assert command[:3] == ["docker", "run", "--rm"]
    assert "-i" in command
    assert "-w" in command
    assert "-e" in command
    assert "OPENAI_API_KEY=demo" in command
    assert "-v" in command
    joined = " ".join(command)
    assert ":/workspace/project:ro" in joined
    assert ":/workspace/project/results:rw" in joined
    assert command[-3:] == ["codex", "exec", "--json"]


def test_codex_docker_runner_build_docker_command_supports_observable_container_mode(
    tmp_path,
):
    runner = CodexDockerRunner(binary_parts=["docker"])
    command = runner.build_docker_command(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        inner_command=["codex", "exec"],
        remove_container=False,
        container_name="codex-observe-run-1",
    )

    assert "--rm" not in command
    assert "--name" in command
    assert "codex-observe-run-1" in command


def test_codex_docker_runner_inspect_image_reports_missing_image(monkeypatch):
    runner = CodexDockerRunner(binary_parts=["docker"])

    def fake_run(command, **kwargs):
        assert kwargs["timeout"] == 15.0
        if command == [
            "docker",
            "image",
            "inspect",
            "ai4s-codex-executor:latest",
        ]:
            return subprocess.CompletedProcess(
                command,
                1,
                stdout=b"",
                stderr=b"Error response from daemon: No such image: ai4s-codex-executor:latest\n",
            )
        if command[:3] == ["docker", "image", "ls"]:
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=b"ubuntu:22.04\tsha256:ubuntu\n",
                stderr=b"",
            )
        raise AssertionError(command)

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.inspect_image(image="ai4s-codex-executor:latest")

    assert result["available"] is False
    assert result["status"] == "missing"
    assert result["tag_resolution_recovered"] is False
    assert result["local_tag_lookup"]["matching_image_id"] == ""
    assert result["timed_out"] is False
    assert result["exit_code"] == 1


def test_codex_docker_runner_inspect_image_recovers_local_id_after_tag_lookup_failure(
    monkeypatch,
):
    runner = CodexDockerRunner(binary_parts=["docker"])
    image_id = "sha256:fac66911200e40ddb77d910f4ececab78bf7694a6ef18f075b4184d485aeb875"
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        assert kwargs["timeout"] == 15.0
        if command == [
            "docker",
            "image",
            "inspect",
            "ai4s-codex-executor:latest",
        ]:
            return subprocess.CompletedProcess(
                command,
                1,
                stdout=b"[]\n",
                stderr=b"Error response from daemon: No such image: ai4s-codex-executor:latest\n",
            )
        if command[:3] == ["docker", "image", "ls"]:
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=(
                    "ai4s-codex-executor:latest\t" + image_id + "\n"
                ).encode("utf-8"),
                stderr=b"",
            )
        if command == ["docker", "image", "inspect", image_id]:
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=("[{\"Id\": \"" + image_id + "\"}]").encode("utf-8"),
                stderr=b"",
            )
        raise AssertionError(command)

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.inspect_image(image="ai4s-codex-executor:latest")

    assert result["available"] is True
    assert result["status"] == "available_by_local_image_id"
    assert result["resolved_image_reference"] == image_id
    assert result["tag_resolution_recovered"] is True
    assert result["exit_code"] == 0
    assert result["requested_tag_inspect"]["exit_code"] == 1
    assert calls[-1] == ["docker", "image", "inspect", image_id]


def test_codex_docker_runner_inspect_image_reports_timeout(monkeypatch):
    runner = CodexDockerRunner(binary_parts=["docker"])

    def fake_run(command, **kwargs):
        raise subprocess.TimeoutExpired(
            cmd=command,
            timeout=kwargs["timeout"],
            output=b"",
            stderr=b"Docker daemon did not answer image inspect.\n",
        )

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.inspect_image(
        image="ai4s-codex-executor:latest",
        timeout_seconds=2,
    )

    assert result["available"] is False
    assert result["status"] == "timeout"
    assert result["timed_out"] is True
    assert "did not answer" in result["stderr"]


def test_codex_docker_runner_run_container_timeout_cleans_up_tracked_container_id(
    tmp_path,
    monkeypatch,
):
    runner = CodexDockerRunner(binary_parts=["docker"])
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        if len(command) >= 2 and command[1] == "run":
            cidfile_path = Path(command[command.index("--cidfile") + 1])
            assert not cidfile_path.exists()
            cidfile_path.parent.mkdir(parents=True, exist_ok=True)
            cidfile_path.write_text("container-123\n", encoding="utf-8")
            raise subprocess.TimeoutExpired(
                cmd=command,
                timeout=kwargs["timeout"],
                output=b"",
                stderr=b"",
            )
        return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.run_container(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        inner_command=["echo", "hello"],
        timeout_seconds=30,
    )

    assert result["execution_status"] == "timeout"
    assert "--cidfile" in calls[0]
    assert calls[1] == ["docker", "stop", "container-123"]
    assert calls[2] == ["docker", "rm", "-f", "container-123"]


def test_codex_docker_runner_run_container_uses_nonexistent_cidfile_for_live_run(
    tmp_path,
    monkeypatch,
):
    runner = CodexDockerRunner(binary_parts=["docker"])

    def fake_run(command, **kwargs):
        if len(command) >= 2 and command[1] == "run":
            cidfile_path = Path(command[command.index("--cidfile") + 1])
            assert not cidfile_path.exists()
        return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.run_container(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        inner_command=["echo", "hello"],
        timeout_seconds=30,
    )

    assert result["execution_status"] == "completed"


def test_codex_docker_runner_reports_startup_timeout_without_daemon_cleanup(
    tmp_path,
    monkeypatch,
):
    runner = CodexDockerRunner(binary_parts=["docker"])
    cleanup_calls: list[list[str]] = []
    spooled_prompts: list[bytes] = []

    class FakePopen:
        def __init__(self, command, **kwargs):
            self.command = list(command)
            self.kwargs = dict(kwargs)
            self.returncode = None
            self.killed = False
            stdin_file = kwargs["stdin"]
            assert stdin_file is not subprocess.PIPE
            assert stdin_file is not None
            spooled_prompts.append(stdin_file.read())
            stdin_file.seek(0)

        def communicate(self, input=None, timeout=None):
            assert input is None
            del timeout
            if not self.killed:
                raise subprocess.TimeoutExpired(
                    cmd=self.command,
                    timeout=1,
                    output=b"",
                    stderr=b"",
                )
            return b"", b"Docker daemon did not confirm container creation\n"

        def kill(self):
            self.killed = True
            self.returncode = -9

    clock = {"value": 0.0}

    def fake_monotonic():
        clock["value"] += 0.1
        return clock["value"]

    def fake_run(command, **kwargs):
        del kwargs
        cleanup_calls.append(list(command))
        return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)
    monkeypatch.setattr(codex_docker_runner_module.time, "monotonic", fake_monotonic)

    result = runner.run_container(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        inner_command=["codex", "exec"],
        container_name="ai4s-paper-v2-planner-demo",
        timeout_seconds=1800,
        startup_timeout_seconds=0.1,
        stdin_text="x" * 357274,
        stdout_path=tmp_path / "stdout.txt",
        stderr_path=tmp_path / "stderr.txt",
    )

    assert result["execution_status"] == "startup_timeout"
    assert result["timed_out"] is True
    assert result["startup_timed_out"] is True
    assert result["container_started"] is False
    assert cleanup_calls == []
    assert spooled_prompts == [b"x" * 357274]


def test_codex_docker_runner_run_container_early_success_artifact_stops_container(
    tmp_path,
    monkeypatch,
):
    runner = CodexDockerRunner(binary_parts=["docker"])
    artifact_path = tmp_path / "paper_codex_v2_raw.md"
    stdout_path = tmp_path / "stdout.txt"
    stderr_path = tmp_path / "stderr.txt"
    cleanup_calls: list[list[str]] = []

    class FakePopen:
        def __init__(self, command, **kwargs):
            self.command = list(command)
            self.kwargs = dict(kwargs)
            self.returncode = None
            self.communicate_count = 0

        def communicate(self, input=None, timeout=None):
            del input
            self.communicate_count += 1
            if self.communicate_count == 1:
                artifact_path.write_text("# Draft\n" + ("x" * 2048), encoding="utf-8")
                raise subprocess.TimeoutExpired(
                    cmd=self.command,
                    timeout=timeout,
                    output=b"",
                    stderr=b"",
                )
            self.returncode = 143
            return b"stdout after stop\n", b"stderr after stop\n"

        def kill(self):
            self.returncode = -9

    def fake_run(command, **kwargs):
        del kwargs
        cleanup_calls.append(list(command))
        return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.run_container(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        inner_command=["codex", "exec"],
        container_name="ai4s-paper-v2-writer-demo",
        timeout_seconds=30,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
        early_success_file_path=artifact_path,
        early_success_absent_path=tmp_path / "final.json",
        early_success_min_bytes=1024,
        early_success_quiescence_seconds=0,
        early_success_poll_seconds=0.01,
    )

    assert result["execution_status"] == "early_success_artifact_ready"
    assert result["timed_out"] is False
    assert result["early_success_artifact_present"] is True
    assert result["early_success_artifact_size"] >= 1024
    assert cleanup_calls[0] == ["docker", "stop", "ai4s-paper-v2-writer-demo"]
    assert cleanup_calls[1] == ["docker", "rm", "-f", "ai4s-paper-v2-writer-demo"]
    assert stdout_path.read_text(encoding="utf-8") == "stdout after stop\n"
    assert stderr_path.read_text(encoding="utf-8") == "stderr after stop\n"


def test_codex_docker_runner_run_container_observable_mode_cleans_up_container_after_completion(
    tmp_path,
    monkeypatch,
):
    runner = CodexDockerRunner(binary_parts=["docker"])
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.run_container(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        inner_command=["echo", "hello"],
        remove_container=False,
        container_name="codex-observe-run-1",
        timeout_seconds=30,
    )

    assert result["execution_status"] == "completed"
    assert calls[0][:2] == ["docker", "run"]
    assert calls[1] == ["docker", "stop", "codex-observe-run-1"]
    assert calls[2] == ["docker", "rm", "-f", "codex-observe-run-1"]


def test_codex_docker_runner_start_session_container_launches_detached_shell(
    tmp_path,
    monkeypatch,
):
    runner = CodexDockerRunner(binary_parts=["docker"])
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        return subprocess.CompletedProcess(command, 0, stdout=b"session-123\n", stderr=b"")

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.start_session_container(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        container_name="codex-session-executor-run-1-stage2-02",
        extra_args=["--gpus", "all"],
    )

    assert result["execution_status"] == "started"
    assert calls[0][:2] == ["docker", "run"]
    assert "-d" in calls[0]
    assert "--entrypoint" in calls[0]
    assert "/bin/sh" in calls[0]
    assert "--gpus" in calls[0]
    assert "all" in calls[0]
    assert calls[0][-2:] == ["-lc", "while true; do sleep 3600; done"]


def test_codex_docker_runner_run_command_in_session_timeout_cleans_up_container(
    tmp_path,
    monkeypatch,
):
    runner = CodexDockerRunner(binary_parts=["docker"])
    stdout_path = tmp_path / "stdout.txt"
    stderr_path = tmp_path / "stderr.txt"
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        if len(command) >= 2 and command[1] == "exec":
            raise subprocess.TimeoutExpired(
                cmd=command,
                timeout=kwargs["timeout"],
                output=b"",
                stderr=b"",
            )
        return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.run_command_in_session(
        container_name="codex-session-executor-run-1-stage2-02",
        inner_command=["/usr/local/bin/codex", "exec", "--json"],
        timeout_seconds=30,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
    )

    assert result["execution_status"] == "timeout"
    assert calls[0][:2] == ["docker", "exec"]
    assert calls[1] == [
        "docker",
        "stop",
        "codex-session-executor-run-1-stage2-02",
    ]
    assert calls[2] == [
        "docker",
        "rm",
        "-f",
        "codex-session-executor-run-1-stage2-02",
    ]


def test_codex_docker_runner_prepare_role_execution_builds_workspace_mounts_and_layout(
    tmp_path,
):
    for dirname in ("agents", "core", "resources", "scripts", "tools", "workflows"):
        (tmp_path / dirname).mkdir(parents=True, exist_ok=True)
    (tmp_path / "main.py").write_text("print('main')\n", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("experiment: {}\n", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("rules\n", encoding="utf-8")
    (tmp_path / "results").mkdir()
    (tmp_path / "experiment_results").mkdir()
    (tmp_path / "ai4s_datasets").mkdir()

    runner = CodexDockerRunner(binary_parts=["docker"])
    prepared = runner.prepare_role_execution(
        run_id="run-1",
        artifact_scope_id="demo_scope",
        role="executor",
        project_root=tmp_path,
        executor_session_index=1,
        executor_attempt_index=1,
    )

    assert prepared["role"] == "executor"
    assert Path(prepared["workspace_manifest"]["workspace_manifest_path"]).exists()
    assert Path(prepared["role_layout"]["codex_home_dir"]).exists()
    assert prepared["mount_plan"]["artifact_scope_id"] == "demo_scope"


def test_codex_docker_runner_run_container_dry_run_returns_command_only(tmp_path):
    runner = CodexDockerRunner(binary_parts=["docker"])
    result = runner.run_container(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        inner_command=["echo", "hello"],
        dry_run=True,
    )

    assert result["execution_status"] == "dry_run"
    assert result["exit_code"] is None
    assert result["command"][-2:] == ["echo", "hello"]


def test_codex_docker_runner_run_container_redacts_sensitive_env_values_in_result(
    tmp_path,
):
    runner = CodexDockerRunner(binary_parts=["docker"])
    result = runner.run_container(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        inner_command=["echo", "hello"],
        env={
            "OPENAI_API_KEY": "demo-key",
            "OPENAI_BASE_URL": "https://right.codes/codex/v1",
            "CODEX_HOME": "/workspace/project/codex_home",
        },
        dry_run=True,
    )

    joined = " ".join(result["command"])
    assert "OPENAI_API_KEY=demo-key" not in joined
    assert "OPENAI_BASE_URL=https://right.codes/codex/v1" not in joined
    assert "OPENAI_API_KEY=<redacted>" in joined
    assert "OPENAI_BASE_URL=<redacted>" in joined
    assert "CODEX_HOME=/workspace/project/codex_home" in joined


def test_codex_docker_runner_run_container_redacts_sensitive_env_values_on_live_result(
    tmp_path,
    monkeypatch,
):
    runner = CodexDockerRunner(binary_parts=["docker"])

    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.run_container(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        inner_command=["echo", "hello"],
        env={
            "OPENAI_API_KEY": "demo-key",
            "OPENAI_BASE_URL": "https://right.codes/codex/v1",
            "CODEX_HOME": "/workspace/project/codex_home",
        },
        timeout_seconds=30,
    )

    joined = " ".join(result["command"])
    assert result["execution_status"] == "completed"
    assert "OPENAI_API_KEY=demo-key" not in joined
    assert "OPENAI_BASE_URL=https://right.codes/codex/v1" not in joined
    assert "OPENAI_API_KEY=<redacted>" in joined
    assert "OPENAI_BASE_URL=<redacted>" in joined
    assert "CODEX_HOME=/workspace/project/codex_home" in joined


def test_codex_docker_runner_run_container_decodes_utf8_stream_bytes(tmp_path, monkeypatch):
    runner = CodexDockerRunner(binary_parts=["docker"])
    stdout_path = tmp_path / "stdout.txt"
    stderr_path = tmp_path / "stderr.txt"

    def fake_run(command, **kwargs):
        assert kwargs["text"] is False
        return subprocess.CompletedProcess(
            command,
            0,
            stdout="执行完成，路径正常\n".encode("utf-8"),
            stderr="提示：已使用镜像内 codex\n".encode("utf-8"),
        )

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.run_container(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        inner_command=["echo", "hello"],
        stdout_path=stdout_path,
        stderr_path=stderr_path,
        timeout_seconds=30,
    )

    assert result["execution_status"] == "completed"
    assert result["exit_code"] == 0
    assert stdout_path.read_text(encoding="utf-8") == "执行完成，路径正常\n"
    assert stderr_path.read_text(encoding="utf-8") == "提示：已使用镜像内 codex\n"


def test_codex_docker_runner_run_container_timeout_decodes_utf8_stream_bytes(
    tmp_path,
    monkeypatch,
):
    runner = CodexDockerRunner(binary_parts=["docker"])
    stdout_path = tmp_path / "stdout.txt"
    stderr_path = tmp_path / "stderr.txt"

    def fake_run(command, **kwargs):
        raise subprocess.TimeoutExpired(
            cmd=command,
            timeout=kwargs["timeout"],
            output="超时前输出：阶段一\n".encode("utf-8"),
            stderr="错误：仍在等待容器退出\n".encode("utf-8"),
        )

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.run_container(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        inner_command=["echo", "hello"],
        stdout_path=stdout_path,
        stderr_path=stderr_path,
        timeout_seconds=30,
    )

    assert result["execution_status"] == "timeout"
    assert result["timed_out"] is True
    assert stdout_path.read_text(encoding="utf-8") == "超时前输出：阶段一\n"
    assert stderr_path.read_text(encoding="utf-8") == "错误：仍在等待容器退出\n"


def test_codex_docker_runner_moves_known_nonfatal_session_warning_to_sidecar(
    tmp_path,
    monkeypatch,
):
    runner = CodexDockerRunner(binary_parts=["docker"])
    stdout_path = tmp_path / "stdout.txt"
    stderr_path = tmp_path / "stderr.txt"

    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(
            command,
            0,
            stdout=b"",
            stderr=(
                "2026-04-29T06:11:06.724246Z ERROR codex_core::session: "
                "failed to record rollout items: thread "
                "019dd7d4-93c8-7703-82ff-09f4c94c18da not found\n"
            ).encode("utf-8"),
        )

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.run_container(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        inner_command=["echo", "hello"],
        stdout_path=stdout_path,
        stderr_path=stderr_path,
        timeout_seconds=30,
    )

    assert result["execution_status"] == "completed"
    assert result["stderr_warning_count"] == 1
    assert result["nonfatal_warnings"] == [
        "2026-04-29T06:11:06.724246Z ERROR codex_core::session: "
        "failed to record rollout items: thread "
        "019dd7d4-93c8-7703-82ff-09f4c94c18da not found"
    ]
    assert stderr_path.read_text(encoding="utf-8") == ""
    warnings_path = Path(result["stderr_warnings_path"])
    assert warnings_path.exists()
    assert "failed to record rollout items: thread" in warnings_path.read_text(
        encoding="utf-8"
    )


def test_codex_docker_runner_keeps_actionable_stderr_while_sidecarring_known_warning(
    tmp_path,
    monkeypatch,
):
    runner = CodexDockerRunner(binary_parts=["docker"])
    stderr_path = tmp_path / "stderr.txt"

    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(
            command,
            0,
            stdout=b"",
            stderr=(
                "2026-04-29T06:11:06.724246Z ERROR codex_core::session: "
                "failed to record rollout items: thread "
                "019dd7d4-93c8-7703-82ff-09f4c94c18da not found\n"
                "real actionable stderr line\n"
            ).encode("utf-8"),
        )

    monkeypatch.setattr(codex_docker_runner_module.subprocess, "run", fake_run)

    result = runner.run_container(
        image="ai4s-codex-executor:latest",
        mount_plan={"mounts": []},
        inner_command=["echo", "hello"],
        stderr_path=stderr_path,
        timeout_seconds=30,
    )

    assert result["execution_status"] == "completed"
    assert result["stderr_warning_count"] == 1
    assert stderr_path.read_text(encoding="utf-8") == "real actionable stderr line\n"
    assert Path(result["stderr_warnings_path"]).read_text(encoding="utf-8") == (
        "2026-04-29T06:11:06.724246Z ERROR codex_core::session: "
        "failed to record rollout items: thread "
        "019dd7d4-93c8-7703-82ff-09f4c94c18da not found\n"
    )


def test_codex_docker_runner_round_trips_project_paths(tmp_path):
    host_path = (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / "run-1"
        / "executor"
        / "session_01"
        / "attempt_01"
        / "prompt.txt"
    )

    container_path = CodexDockerRunner.host_path_to_container_path(
        host_path,
        project_root=tmp_path,
    )

    assert container_path == (
        "/workspace/project/experiment_results/codex_runs/run-1/"
        "executor/session_01/attempt_01/prompt.txt"
    )
    assert CodexDockerRunner.container_path_to_host_path(
        container_path,
        project_root=tmp_path,
    ) == host_path.resolve()


def test_run_codex_exec_via_docker_session_exec_preserves_codex_entrypoint(
    tmp_path,
    monkeypatch,
):
    captured: dict[str, object] = {}

    def fake_is_container_running(self, *, container_name):
        del self
        captured["container_name"] = container_name
        return True

    def fake_run_command_in_session(self, *, container_name, inner_command, **kwargs):
        del self
        captured["session_container_name"] = container_name
        captured["inner_command"] = list(inner_command)
        captured["run_kwargs"] = dict(kwargs)
        return {
            "schema_version": "codex_docker_session_result_v1",
            "command": ["docker", "exec", container_name, *list(inner_command)],
            "container_name": container_name,
            "exit_code": 0,
            "timed_out": False,
            "execution_status": "completed",
            "stdout_path": str(kwargs.get("stdout_path", "") or ""),
            "stderr_path": str(kwargs.get("stderr_path", "") or ""),
            "stderr_warnings_path": "",
            "stderr_warning_count": 0,
            "nonfatal_warnings": [],
        }

    monkeypatch.setattr(
        paper_codex_docker_module.CodexDockerRunner,
        "is_container_running",
        fake_is_container_running,
    )
    monkeypatch.setattr(
        paper_codex_docker_module.CodexDockerRunner,
        "run_command_in_session",
        fake_run_command_in_session,
    )

    project_root = tmp_path / "workspace"
    working_dir = project_root / "package"
    working_dir.mkdir(parents=True, exist_ok=True)
    output_schema_path = project_root / "resources" / "schema.json"
    output_schema_path.parent.mkdir(parents=True, exist_ok=True)
    output_schema_path.write_text("{}", encoding="utf-8")
    final_output_path = working_dir / "codex_route" / "reports" / "paper_codex_route_final.json"
    stdout_path = working_dir / "codex_route" / "reports" / "stdout.txt"
    stderr_path = working_dir / "codex_route" / "reports" / "stderr.txt"
    events_output_path = working_dir / "codex_route" / "reports" / "events.jsonl"
    codex_home_dir = working_dir / "codex_route" / "reports" / "docker_codex_home"
    session_status_path = project_root / "session.json"

    result = paper_codex_docker_module.run_codex_exec_via_docker(
        prompt="Write the paper.",
        project_root=project_root,
        working_dir=working_dir,
        output_schema_path=output_schema_path,
        final_output_path=final_output_path,
        sandbox="workspace-write",
        model="gpt-5.4",
        timeout_seconds=60,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
        events_output_path=events_output_path,
        codex_home_dir=codex_home_dir,
        mount_plan={"mounts": []},
        dry_run=False,
        session_container_name="paper-session",
        session_status_path=session_status_path,
    )

    assert captured["session_container_name"] == "paper-session"
    assert captured["inner_command"][:2] == ["/usr/local/bin/codex", "exec"]
    assert captured["inner_command"][2:4] == ["--cd", "/workspace/project/package"]
    assert result["docker_result"]["execution_status"] == "completed"


def test_run_codex_exec_via_docker_one_shot_uses_named_container(
    tmp_path,
    monkeypatch,
):
    captured: dict[str, object] = {}

    def fake_run_container(
        self,
        *,
        image,
        mount_plan,
        inner_command,
        workdir,
        container_name=None,
        **kwargs,
    ):
        del self, mount_plan, workdir, kwargs
        captured["container_name"] = container_name
        captured["inner_command"] = list(inner_command)
        return {
            "schema_version": "codex_docker_runner_result_v1",
            "command": [
                "docker",
                "run",
                "--name",
                container_name,
                image,
                *list(inner_command),
            ],
            "image": image,
            "container_name": container_name,
            "exit_code": 0,
            "timed_out": False,
            "execution_status": "completed",
            "stdout_path": "",
            "stderr_path": "",
            "stderr_warnings_path": "",
            "stderr_warning_count": 0,
            "nonfatal_warnings": [],
        }

    monkeypatch.setattr(
        paper_codex_docker_module.CodexDockerRunner,
        "run_container",
        fake_run_container,
    )

    project_root = tmp_path / "workspace"
    working_dir = project_root / "package"
    working_dir.mkdir(parents=True, exist_ok=True)
    output_schema_path = project_root / "resources" / "schema.json"
    output_schema_path.parent.mkdir(parents=True, exist_ok=True)
    output_schema_path.write_text("{}", encoding="utf-8")

    result = paper_codex_docker_module.run_codex_exec_via_docker(
        prompt="Plan the paper.",
        project_root=project_root,
        working_dir=working_dir,
        output_schema_path=output_schema_path,
        final_output_path=working_dir / "final.json",
        sandbox="workspace-write",
        model="gpt-5.4",
        timeout_seconds=60,
        stdout_path=working_dir / "stdout.txt",
        stderr_path=working_dir / "stderr.txt",
        events_output_path=working_dir / "events.jsonl",
        codex_home_dir=working_dir / "docker_codex_home",
        mount_plan={"mounts": []},
        dry_run=False,
        container_name="ai4s-paper-v2-planner-demo",
    )

    assert captured["container_name"] == "ai4s-paper-v2-planner-demo"
    assert captured["inner_command"][:2] == ["exec", "--cd"]
    assert "--name" in result["docker_result"]["command"]
    assert result["container_name"] == "ai4s-paper-v2-planner-demo"


def test_run_codex_exec_via_docker_stops_before_run_when_image_is_missing(
    tmp_path,
    monkeypatch,
):
    run_calls: list[dict[str, object]] = []

    def fake_inspect_image(self, *, image, timeout_seconds):
        del self
        assert image == "ai4s-codex-executor:latest"
        assert timeout_seconds == 15
        return {
            "schema_version": "codex_docker_image_preflight_result_v1",
            "command": ["docker", "image", "inspect", image],
            "image": image,
            "available": False,
            "status": "missing",
            "exit_code": 1,
            "timed_out": False,
            "stdout": "",
            "stderr": "Error response from daemon: No such image: ai4s-codex-executor:latest",
        }

    def fake_run_container(self, **kwargs):
        del self
        run_calls.append(dict(kwargs))
        raise AssertionError("docker run must not execute after a missing-image preflight")

    monkeypatch.setattr(
        paper_codex_docker_module.CodexDockerRunner,
        "inspect_image",
        fake_inspect_image,
    )
    monkeypatch.setattr(
        paper_codex_docker_module.CodexDockerRunner,
        "run_container",
        fake_run_container,
    )

    project_root = tmp_path / "workspace"
    working_dir = project_root / "package"
    working_dir.mkdir(parents=True, exist_ok=True)
    output_schema_path = project_root / "resources" / "schema.json"
    output_schema_path.parent.mkdir(parents=True, exist_ok=True)
    output_schema_path.write_text("{}", encoding="utf-8")
    stderr_path = working_dir / "stderr.txt"

    result = paper_codex_docker_module.run_codex_exec_via_docker(
        prompt="Plan the paper.",
        project_root=project_root,
        working_dir=working_dir,
        output_schema_path=output_schema_path,
        final_output_path=working_dir / "final.json",
        sandbox="workspace-write",
        model="gpt-5.4",
        timeout_seconds=60,
        startup_timeout_seconds=90,
        image_preflight_timeout_seconds=15,
        stdout_path=working_dir / "stdout.txt",
        stderr_path=stderr_path,
        events_output_path=working_dir / "events.jsonl",
        codex_home_dir=working_dir / "docker_codex_home",
        mount_plan={"mounts": []},
        dry_run=False,
        container_name="ai4s-paper-v2-planner-demo",
    )

    assert run_calls == []
    assert result["docker_result"]["execution_status"] == "image_missing"
    assert result["docker_result"]["image_preflight"]["status"] == "missing"
    assert "No such image" in stderr_path.read_text(encoding="utf-8")


def test_run_codex_exec_via_docker_uses_recovered_local_image_id(
    tmp_path,
    monkeypatch,
):
    captured: dict[str, object] = {}
    image_id = "sha256:fac66911200e40ddb77d910f4ececab78bf7694a6ef18f075b4184d485aeb875"

    def fake_inspect_image(self, *, image, timeout_seconds):
        del self
        assert image == "ai4s-codex-executor:latest"
        assert timeout_seconds == 15
        return {
            "schema_version": "codex_docker_image_preflight_result_v1",
            "command": ["docker", "image", "inspect", image],
            "image": image,
            "available": True,
            "status": "available_by_local_image_id",
            "resolved_image_reference": image_id,
            "tag_resolution_recovered": True,
            "exit_code": 0,
            "timed_out": False,
            "stdout": "[]",
            "stderr": "",
        }

    def fake_run_container(self, **kwargs):
        del self
        captured.update(kwargs)
        return {
            "schema_version": "codex_docker_runner_result_v1",
            "command": ["docker", "run", kwargs["image"]],
            "image": kwargs["image"],
            "container_name": kwargs.get("container_name", ""),
            "exit_code": 0,
            "timed_out": False,
            "execution_status": "completed",
            "stdout_path": "",
            "stderr_path": "",
            "stderr_warnings_path": "",
            "stderr_warning_count": 0,
            "nonfatal_warnings": [],
        }

    monkeypatch.setattr(
        paper_codex_docker_module.CodexDockerRunner,
        "inspect_image",
        fake_inspect_image,
    )
    monkeypatch.setattr(
        paper_codex_docker_module.CodexDockerRunner,
        "run_container",
        fake_run_container,
    )

    project_root = tmp_path / "workspace"
    working_dir = project_root / "package"
    working_dir.mkdir(parents=True)
    output_schema_path = project_root / "resources" / "schema.json"
    output_schema_path.parent.mkdir(parents=True)
    output_schema_path.write_text("{}", encoding="utf-8")

    result = paper_codex_docker_module.run_codex_exec_via_docker(
        prompt="Plan the paper.",
        project_root=project_root,
        working_dir=working_dir,
        output_schema_path=output_schema_path,
        final_output_path=working_dir / "final.json",
        sandbox="workspace-write",
        model="gpt-5.4",
        timeout_seconds=60,
        startup_timeout_seconds=90,
        image_preflight_timeout_seconds=15,
        stdout_path=working_dir / "stdout.txt",
        stderr_path=working_dir / "stderr.txt",
        events_output_path=working_dir / "events.jsonl",
        codex_home_dir=working_dir / "docker_codex_home",
        mount_plan={"mounts": []},
        dry_run=False,
        container_name="ai4s-paper-v2-planner-demo",
    )

    assert captured["image"] == image_id
    assert result["docker_result"]["requested_image"] == (
        "ai4s-codex-executor:latest"
    )
    assert result["docker_result"]["image_preflight"]["tag_resolution_recovered"] is True


def test_run_codex_exec_via_docker_passes_early_success_artifact_options(
    tmp_path,
    monkeypatch,
):
    captured: dict[str, object] = {}

    def fake_run_container(self, **kwargs):
        del self
        captured.update(kwargs)
        return {
            "schema_version": "codex_docker_runner_result_v1",
            "command": ["docker", "run"],
            "image": kwargs["image"],
            "container_name": kwargs.get("container_name", ""),
            "exit_code": None,
            "timed_out": False,
            "execution_status": "early_success_artifact_ready",
            "stdout_path": "",
            "stderr_path": "",
            "stderr_warnings_path": "",
            "stderr_warning_count": 0,
            "nonfatal_warnings": [],
            "early_success_artifact_path": str(kwargs["early_success_file_path"]),
            "early_success_artifact_present": True,
        }

    monkeypatch.setattr(
        paper_codex_docker_module.CodexDockerRunner,
        "run_container",
        fake_run_container,
    )

    project_root = tmp_path / "workspace"
    working_dir = project_root / "package"
    working_dir.mkdir(parents=True, exist_ok=True)
    output_schema_path = project_root / "resources" / "schema.json"
    output_schema_path.parent.mkdir(parents=True, exist_ok=True)
    output_schema_path.write_text("{}", encoding="utf-8")
    early_artifact_path = working_dir / "paper_codex_v2_raw.md"
    final_output_path = working_dir / "final.json"

    result = paper_codex_docker_module.run_codex_exec_via_docker(
        prompt="Write the paper.",
        project_root=project_root,
        working_dir=working_dir,
        output_schema_path=output_schema_path,
        final_output_path=final_output_path,
        sandbox="workspace-write",
        model="gpt-5.4",
        timeout_seconds=60,
        stdout_path=working_dir / "stdout.txt",
        stderr_path=working_dir / "stderr.txt",
        events_output_path=working_dir / "events.jsonl",
        codex_home_dir=working_dir / "docker_codex_home",
        mount_plan={"mounts": []},
        dry_run=False,
        container_name="ai4s-paper-v2-writer-demo",
        early_success_file_path=early_artifact_path,
        early_success_absent_path=final_output_path,
        early_success_min_bytes=1024,
        early_success_quiescence_seconds=5,
        early_success_poll_seconds=1,
    )

    assert Path(captured["early_success_file_path"]) == early_artifact_path.resolve()
    assert Path(captured["early_success_absent_path"]) == final_output_path.resolve()
    assert captured["early_success_min_bytes"] == 1024
    assert result["early_success_file_path"] == str(early_artifact_path.resolve())
    assert result["early_success_absent_path"] == str(final_output_path.resolve())


def test_build_paper_codex_workspace_copy_quarantines_workspace_after_delete_failure(
    tmp_path,
    monkeypatch,
):
    workspace_root = tmp_path / "content_reviewer_workspace"
    stale_file = workspace_root / "package" / "paper_stage" / "reviews" / "docker_codex_home" / ".tmp" / "plugins" / "cache.txt"
    stale_file.parent.mkdir(parents=True, exist_ok=True)
    stale_file.write_text("stale cache", encoding="utf-8")
    project_dir = tmp_path / "project"
    repo_root = tmp_path / "repo"
    project_dir.mkdir()
    repo_root.mkdir()

    original_rmtree = paper_codex_docker_module.shutil.rmtree
    fixed_uuid = "fixedquarantineuuid"
    rmtree_calls: list[Path] = []

    class _FixedUuid:
        hex = fixed_uuid

    def fake_rmtree(path, *args, **kwargs):
        resolved_path = Path(path).resolve()
        rmtree_calls.append(resolved_path)
        if resolved_path == workspace_root.resolve():
            raise PermissionError("[WinError 5] Access is denied")
        return original_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(paper_codex_docker_module.shutil, "rmtree", fake_rmtree)
    monkeypatch.setattr(paper_codex_docker_module.uuid, "uuid4", lambda: _FixedUuid())

    manifest = paper_codex_docker_module.build_paper_codex_workspace_copy(
        workspace_root=workspace_root,
        project_dir=project_dir,
        project_relative_paths=[],
        repo_root=repo_root,
        repo_relative_paths=[],
        role="content_reviewer",
    )

    quarantine_path = workspace_root.with_name(
        f"{workspace_root.name}.stale.{fixed_uuid}"
    ).resolve()

    assert Path(manifest["workspace_root"]).resolve() == workspace_root.resolve()
    assert (workspace_root / "package").exists()
    assert not quarantine_path.exists()
    assert rmtree_calls[0] == workspace_root.resolve()
    assert quarantine_path in rmtree_calls


def test_build_paper_codex_workspace_copy_uses_fallback_root_when_delete_and_quarantine_fail(
    tmp_path,
    monkeypatch,
):
    workspace_root = tmp_path / "writer_workspace"
    stale_file = workspace_root / "package" / "docker_codex_home" / ".tmp" / "cache.txt"
    stale_file.parent.mkdir(parents=True, exist_ok=True)
    stale_file.write_text("locked cache", encoding="utf-8")
    project_dir = tmp_path / "project"
    repo_root = tmp_path / "repo"
    project_bundle = project_dir / "paper_stage_v2" / "bundles" / "writer_draft_bundle.json"
    repo_schema = repo_root / "resources" / "codex_schemas" / "writer_schema.json"
    project_bundle.parent.mkdir(parents=True, exist_ok=True)
    repo_schema.parent.mkdir(parents=True, exist_ok=True)
    project_bundle.write_text("{}", encoding="utf-8")
    repo_schema.write_text("{}", encoding="utf-8")

    original_rmtree = paper_codex_docker_module.shutil.rmtree
    original_replace = paper_codex_docker_module.os.replace
    uuid_values = iter(["fixedquarantineuuid", "fixedfallbackuuid"])

    class _FixedUuid:
        def __init__(self, value: str):
            self.hex = value

    def fake_uuid4():
        try:
            return _FixedUuid(next(uuid_values))
        except StopIteration:
            return _FixedUuid("fixedatomicuuid")

    def fake_rmtree(path, *args, **kwargs):
        if Path(path).resolve() == workspace_root.resolve():
            raise PermissionError("[WinError 5] Access is denied")
        return original_rmtree(path, *args, **kwargs)

    def fake_replace(source, destination):
        if Path(source).resolve() == workspace_root.resolve():
            raise PermissionError("[WinError 5] Access is denied")
        return original_replace(source, destination)

    monkeypatch.setattr(paper_codex_docker_module.shutil, "rmtree", fake_rmtree)
    monkeypatch.setattr(paper_codex_docker_module.os, "replace", fake_replace)
    monkeypatch.setattr(paper_codex_docker_module.uuid, "uuid4", fake_uuid4)

    manifest = paper_codex_docker_module.build_paper_codex_workspace_copy(
        workspace_root=workspace_root,
        project_dir=project_dir,
        project_relative_paths=["paper_stage_v2/bundles/writer_draft_bundle.json"],
        repo_root=repo_root,
        repo_relative_paths=["resources/codex_schemas/writer_schema.json"],
        role="writer",
    )

    fallback_root = workspace_root.with_name(
        "writer_workspace.fallback.fixedfallbackuuid"
    ).resolve()

    assert Path(manifest["requested_workspace_root"]).resolve() == workspace_root.resolve()
    assert Path(manifest["workspace_root"]).resolve() == fallback_root
    assert manifest["workspace_root_cleanup_status"] == "fallback_root_after_cleanup_failed"
    assert "PermissionError" in manifest["workspace_root_cleanup_error"]
    assert stale_file.exists()
    assert (fallback_root / "package" / "paper_stage_v2" / "bundles" / "writer_draft_bundle.json").exists()
    assert (fallback_root / "resources" / "codex_schemas" / "writer_schema.json").exists()
    assert Path(manifest["workspace_manifest_path"]).resolve() == (
        fallback_root / "workspace_manifest.json"
    ).resolve()
