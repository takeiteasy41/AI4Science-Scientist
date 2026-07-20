from __future__ import annotations

import locale
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_text
from core.codex_mount_plan import build_codex_mount_plan
from core.codex_role_layout import ensure_codex_role_layout
from core.codex_workspace_builder import build_workspace_copy
from core.codex_workspace_policy import normalize_codex_workspace_role


def _resolve_project_root(project_root: Any | None = None) -> Path:
    if project_root is None:
        return Path(__file__).resolve().parents[1]
    return Path(project_root).resolve()


class CodexDockerRunner:
    _NONFATAL_STDERR_PATTERNS = (
        re.compile(
            r"^.*codex_core::session: failed to record rollout items: thread [0-9a-f-]+ not found$"
        ),
    )
    _PERSIST_RAW_ENV_KEYS = {"CODEX_HOME"}
    _SESSION_KEEPALIVE_COMMAND = ["-lc", "while true; do sleep 3600; done"]

    def __init__(
        self,
        *,
        binary_parts: list[str] | tuple[str, ...] | None = None,
    ) -> None:
        self.binary_parts = list(binary_parts or ["docker"])

    def build_docker_command(
        self,
        *,
        image: str,
        mount_plan: dict[str, Any],
        inner_command: list[str] | tuple[str, ...],
        workdir: str = "/workspace/project",
        remove_container: bool = True,
        container_name: str | None = None,
        cidfile_path: Any | None = None,
        keep_stdin_open: bool = False,
        env: dict[str, Any] | None = None,
        extra_args: list[str] | tuple[str, ...] | None = None,
    ) -> list[str]:
        command = [*self.binary_parts, "run"]
        if remove_container:
            command.append("--rm")
        normalized_container_name = str(container_name or "").strip()
        if normalized_container_name:
            command.extend(["--name", normalized_container_name])
        normalized_cidfile_path = str(cidfile_path or "").strip()
        if normalized_cidfile_path:
            command.extend(["--cidfile", normalized_cidfile_path])
        if keep_stdin_open:
            command.append("-i")
        command.extend(["-w", str(workdir or "/workspace/project")])
        for key, value in (env or {}).items():
            key_text = str(key or "").strip()
            if not key_text:
                continue
            command.extend(["-e", f"{key_text}={str(value or '')}"])

        mounts = mount_plan.get("mounts", [])
        if isinstance(mounts, list):
            for mount in mounts:
                if not isinstance(mount, dict):
                    continue
                host_path = str(mount.get("host_path", "") or "").strip()
                container_path = str(mount.get("container_path", "") or "").strip()
                permission = str(mount.get("permission", "") or "").strip()
                if not host_path or not container_path:
                    continue
                access_mode = "ro" if permission == "read_only" else "rw"
                command.extend(["-v", f"{host_path}:{container_path}:{access_mode}"])

        if extra_args:
            command.extend(str(item) for item in extra_args if str(item).strip())
        command.append(str(image))
        command.extend(str(item) for item in inner_command if str(item).strip())
        return command

    def inspect_image(
        self,
        *,
        image: Any,
        timeout_seconds: int | float = 15.0,
    ) -> dict[str, Any]:
        normalized_image = str(image or "").strip()
        command = [*self.binary_parts, "image", "inspect", normalized_image]
        result = {
            "schema_version": "codex_docker_image_preflight_result_v1",
            "command": self._sanitize_persisted_command(command),
            "image": normalized_image,
            "resolved_image_reference": normalized_image,
            "tag_resolution_recovered": False,
            "available": False,
            "status": "pending",
            "exit_code": None,
            "timed_out": False,
            "stdout": "",
            "stderr": "",
        }
        if not normalized_image:
            result["status"] = "invalid_image"
            result["stderr"] = "Docker image name is empty."
            return result
        try:
            completed = subprocess.run(
                command,
                text=False,
                capture_output=True,
                timeout=max(0.1, float(timeout_seconds)),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            result["status"] = "timeout"
            result["timed_out"] = True
            result["stdout"] = self._decode_subprocess_stream(exc.stdout)
            result["stderr"] = self._decode_subprocess_stream(exc.stderr)
            return result
        except OSError as exc:
            result["status"] = "unavailable"
            result["stderr"] = str(exc)
            return result

        stdout_text = self._decode_subprocess_stream(completed.stdout)
        stderr_text = self._decode_subprocess_stream(completed.stderr)
        result["exit_code"] = int(completed.returncode)
        result["stdout"] = stdout_text
        result["stderr"] = stderr_text
        if completed.returncode == 0:
            result["available"] = True
            result["status"] = "available"
        elif "no such image" in stderr_text.lower():
            result["status"] = "missing"
            result["requested_tag_inspect"] = {
                "command": list(result["command"]),
                "exit_code": result["exit_code"],
                "timed_out": result["timed_out"],
                "stdout": stdout_text,
                "stderr": stderr_text,
            }
            list_command = [
                *self.binary_parts,
                "image",
                "ls",
                "--no-trunc",
                "--format",
                "{{.Repository}}:{{.Tag}}\t{{.ID}}",
            ]
            local_tag_lookup: dict[str, Any] = {
                "command": self._sanitize_persisted_command(list_command),
                "exit_code": None,
                "timed_out": False,
                "matching_image_id": "",
            }
            try:
                listed = subprocess.run(
                    list_command,
                    text=False,
                    capture_output=True,
                    timeout=max(0.1, float(timeout_seconds)),
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                local_tag_lookup["timed_out"] = True
                local_tag_lookup["stderr"] = self._decode_subprocess_stream(exc.stderr)
            except OSError as exc:
                local_tag_lookup["stderr"] = str(exc)
            else:
                listed_stdout = self._decode_subprocess_stream(listed.stdout)
                listed_stderr = self._decode_subprocess_stream(listed.stderr)
                local_tag_lookup.update(
                    {
                        "exit_code": int(listed.returncode),
                        "stdout": listed_stdout,
                        "stderr": listed_stderr,
                    }
                )
                if listed.returncode == 0:
                    for line in listed_stdout.splitlines():
                        image_reference, separator, image_id = line.partition("\t")
                        if separator and image_reference.strip() == normalized_image:
                            local_tag_lookup["matching_image_id"] = image_id.strip()
                            break
            result["local_tag_lookup"] = local_tag_lookup
            local_image_id = str(local_tag_lookup.get("matching_image_id", "") or "").strip()
            if local_image_id:
                local_id_command = [*self.binary_parts, "image", "inspect", local_image_id]
                try:
                    local_id_inspect = subprocess.run(
                        local_id_command,
                        text=False,
                        capture_output=True,
                        timeout=max(0.1, float(timeout_seconds)),
                        check=False,
                    )
                except subprocess.TimeoutExpired as exc:
                    result["local_image_id_inspect"] = {
                        "command": self._sanitize_persisted_command(local_id_command),
                        "exit_code": None,
                        "timed_out": True,
                        "stdout": self._decode_subprocess_stream(exc.stdout),
                        "stderr": self._decode_subprocess_stream(exc.stderr),
                    }
                except OSError as exc:
                    result["local_image_id_inspect"] = {
                        "command": self._sanitize_persisted_command(local_id_command),
                        "exit_code": None,
                        "timed_out": False,
                        "stdout": "",
                        "stderr": str(exc),
                    }
                else:
                    local_id_stdout = self._decode_subprocess_stream(
                        local_id_inspect.stdout
                    )
                    local_id_stderr = self._decode_subprocess_stream(
                        local_id_inspect.stderr
                    )
                    result["local_image_id_inspect"] = {
                        "command": self._sanitize_persisted_command(local_id_command),
                        "exit_code": int(local_id_inspect.returncode),
                        "timed_out": False,
                        "stdout": local_id_stdout,
                        "stderr": local_id_stderr,
                    }
                    if local_id_inspect.returncode == 0:
                        result.update(
                            {
                                "command": self._sanitize_persisted_command(
                                    local_id_command
                                ),
                                "exit_code": int(local_id_inspect.returncode),
                                "timed_out": False,
                                "stdout": local_id_stdout,
                                "stderr": local_id_stderr,
                                "available": True,
                                "status": "available_by_local_image_id",
                                "resolved_image_reference": local_image_id,
                                "tag_resolution_recovered": True,
                            }
                        )
        else:
            result["status"] = "unavailable"
        return result

    def prepare_role_execution(
        self,
        *,
        run_id: Any,
        artifact_scope_id: Any,
        role: Any = "executor",
        stage_name: Any | None = None,
        project_root: Any | None = None,
        executor_session_index: int = 1,
        executor_attempt_index: int = 1,
        reviewer_round_index: int = 1,
    ) -> dict[str, Any]:
        normalized_role = normalize_codex_workspace_role(role)
        resolved_project_root = _resolve_project_root(project_root)
        workspace_manifest = build_workspace_copy(
            run_id=run_id,
            role=normalized_role,
            stage_name=stage_name,
            project_root=resolved_project_root,
            executor_session_index=executor_session_index,
            executor_attempt_index=executor_attempt_index,
            reviewer_round_index=reviewer_round_index,
        )
        role_layout = ensure_codex_role_layout(
            run_id=run_id,
            role=normalized_role,
            stage_name=stage_name,
            project_root=resolved_project_root,
            executor_session_index=executor_session_index,
            executor_attempt_index=executor_attempt_index,
            reviewer_round_index=reviewer_round_index,
        )
        mount_plan = build_codex_mount_plan(
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
            role=normalized_role,
            stage_name=stage_name,
            project_root=resolved_project_root,
            executor_session_index=executor_session_index,
            executor_attempt_index=executor_attempt_index,
            reviewer_round_index=reviewer_round_index,
        )
        return {
            "role": normalized_role,
            "workspace_manifest": workspace_manifest,
            "role_layout": role_layout,
            "mount_plan": mount_plan,
        }

    def start_session_container(
        self,
        *,
        image: str,
        mount_plan: dict[str, Any],
        container_name: str,
        workdir: str = "/workspace/project",
        env: dict[str, Any] | None = None,
        extra_args: list[str] | tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        command = self.build_docker_command(
            image=image,
            mount_plan=mount_plan,
            inner_command=self._SESSION_KEEPALIVE_COMMAND,
            workdir=workdir,
            remove_container=False,
            container_name=container_name,
            keep_stdin_open=False,
            env=env,
            extra_args=["-d", "--entrypoint", "/bin/sh", *(extra_args or ())],
        )
        sanitized_command = self._sanitize_persisted_command(command)
        result = {
            "schema_version": "codex_docker_session_start_result_v1",
            "command": sanitized_command,
            "image": str(image or "").strip(),
            "container_name": str(container_name or "").strip(),
            "exit_code": None,
            "timed_out": False,
            "execution_status": "pending",
        }
        try:
            completed = subprocess.run(
                command,
                text=False,
                capture_output=True,
                timeout=60.0,
                check=False,
            )
        except subprocess.TimeoutExpired:
            self.cleanup_session_container(container_name=container_name)
            result["timed_out"] = True
            result["execution_status"] = "timeout"
            return result
        except Exception:
            self.cleanup_session_container(container_name=container_name)
            raise
        result["exit_code"] = int(completed.returncode)
        result["execution_status"] = (
            "started" if completed.returncode == 0 else "failed"
        )
        if completed.returncode != 0:
            self.cleanup_session_container(container_name=container_name)
        return result

    def run_command_in_session(
        self,
        *,
        container_name: str,
        inner_command: list[str] | tuple[str, ...],
        timeout_seconds: int | float = 900,
        stdin_text: str | None = None,
        stdout_path: Any | None = None,
        stderr_path: Any | None = None,
        preserve_container_on_timeout: bool = False,
    ) -> dict[str, Any]:
        command = [
            *self.binary_parts,
            "exec",
        ]
        if stdin_text is not None:
            command.append("-i")
        normalized_container_name = str(container_name or "").strip()
        if normalized_container_name:
            command.append(normalized_container_name)
        command.extend(str(item) for item in inner_command if str(item).strip())
        result = {
            "schema_version": "codex_docker_runner_result_v1",
            "command": self._sanitize_persisted_command(command),
            "image": "",
            "container_name": normalized_container_name,
            "exit_code": None,
            "timed_out": False,
            "execution_status": "pending",
            "stdout_path": str(Path(stdout_path).resolve()) if stdout_path else "",
            "stderr_path": str(Path(stderr_path).resolve()) if stderr_path else "",
            "stderr_warnings_path": "",
            "stderr_warning_count": 0,
            "nonfatal_warnings": [],
        }
        stdin_bytes = (
            str(stdin_text or "").encode("utf-8") if stdin_text is not None else None
        )
        try:
            completed = subprocess.run(
                command,
                text=False,
                input=stdin_bytes,
                capture_output=True,
                timeout=float(timeout_seconds),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            container_preserved = False
            if preserve_container_on_timeout and normalized_container_name:
                container_preserved = self._interrupt_session_processes(
                    container_name=normalized_container_name
                )
            if not container_preserved:
                self.cleanup_session_container(container_name=normalized_container_name)
            stdout_text = self._decode_subprocess_stream(exc.stdout)
            stderr_text = self._decode_subprocess_stream(exc.stderr)
            actionable_stderr, warning_lines = self._split_nonfatal_stderr_lines(
                stderr_text
            )
            self._persist_stream(stdout_path, stdout_text)
            self._persist_stream(stderr_path, actionable_stderr)
            warnings_path = self._persist_warning_sidecar(stderr_path, warning_lines)
            result["stderr_warnings_path"] = warnings_path
            result["stderr_warning_count"] = len(warning_lines)
            result["nonfatal_warnings"] = warning_lines
            result["timed_out"] = True
            result["execution_status"] = "timeout"
            result["session_container_preserved_on_timeout"] = container_preserved
            return result
        except Exception:
            self.cleanup_session_container(container_name=normalized_container_name)
            raise

        stdout_text = self._decode_subprocess_stream(completed.stdout)
        stderr_text = self._decode_subprocess_stream(completed.stderr)
        actionable_stderr, warning_lines = self._split_nonfatal_stderr_lines(
            stderr_text
        )
        self._persist_stream(stdout_path, stdout_text)
        self._persist_stream(stderr_path, actionable_stderr)
        warnings_path = self._persist_warning_sidecar(stderr_path, warning_lines)
        result["stderr_warnings_path"] = warnings_path
        result["stderr_warning_count"] = len(warning_lines)
        result["nonfatal_warnings"] = warning_lines
        result["exit_code"] = int(completed.returncode)
        result["execution_status"] = (
            "completed" if completed.returncode == 0 else "failed"
        )
        return result

    def is_container_running(self, *, container_name: str) -> bool:
        normalized_container_name = str(container_name or "").strip()
        if not normalized_container_name:
            return False
        command = [
            *self.binary_parts,
            "inspect",
            "-f",
            "{{.State.Running}}",
            normalized_container_name,
        ]
        try:
            completed = subprocess.run(
                command,
                text=False,
                capture_output=True,
                timeout=20.0,
                check=False,
            )
        except Exception:
            return False
        if int(completed.returncode) != 0:
            return False
        stdout_text = self._decode_subprocess_stream(completed.stdout).strip().lower()
        return stdout_text == "true"

    def _interrupt_session_processes(
        self,
        *,
        container_name: str,
    ) -> bool:
        normalized_container_name = str(container_name or "").strip()
        if not normalized_container_name:
            return False
        maintenance_commands = [
            [
                "exec",
                normalized_container_name,
                "/bin/sh",
                "-lc",
                "pkill -f '/usr/local/bin/codex' || true",
            ],
            [
                "exec",
                normalized_container_name,
                "/bin/sh",
                "-lc",
                "pkill -f 'codex-linux-sandbox' || true",
            ],
        ]
        for command_parts in maintenance_commands:
            self._run_cleanup_command(command_parts)
        return True

    def cleanup_session_container(
        self,
        *,
        container_name: str,
    ) -> None:
        self._cleanup_tracked_container(
            container_name=container_name,
            cidfile_path=None,
        )

    def run_container(
        self,
        *,
        image: str,
        mount_plan: dict[str, Any],
        inner_command: list[str] | tuple[str, ...],
        workdir: str = "/workspace/project",
        remove_container: bool = True,
        container_name: str | None = None,
        env: dict[str, Any] | None = None,
        extra_args: list[str] | tuple[str, ...] | None = None,
        timeout_seconds: int | float = 900,
        startup_timeout_seconds: int | float | None = None,
        stdin_text: str | None = None,
        stdout_path: Any | None = None,
        stderr_path: Any | None = None,
        dry_run: bool = False,
        early_success_file_path: Any | None = None,
        early_success_absent_path: Any | None = None,
        early_success_min_bytes: int = 1,
        early_success_quiescence_seconds: int | float = 5.0,
        early_success_poll_seconds: int | float = 1.0,
    ) -> dict[str, Any]:
        container_tracking_path = (
            self._create_container_tracking_path(stderr_path=stderr_path)
            if not dry_run
            else None
        )
        command = self.build_docker_command(
            image=image,
            mount_plan=mount_plan,
            inner_command=inner_command,
            workdir=workdir,
            remove_container=remove_container,
            container_name=container_name,
            cidfile_path=container_tracking_path,
            keep_stdin_open=stdin_text is not None,
            env=env,
            extra_args=extra_args,
        )
        sanitized_command = self._sanitize_persisted_command(command)
        result = {
            "schema_version": "codex_docker_runner_result_v1",
            "command": sanitized_command,
            "image": str(image or "").strip(),
            "container_name": str(container_name or "").strip(),
            "exit_code": None,
            "timed_out": False,
            "startup_timeout_seconds": (
                max(0.05, float(startup_timeout_seconds))
                if startup_timeout_seconds is not None
                else None
            ),
            "startup_timed_out": False,
            "container_started": False,
            "execution_status": "dry_run" if dry_run else "pending",
            "stdout_path": str(Path(stdout_path).resolve()) if stdout_path else "",
            "stderr_path": str(Path(stderr_path).resolve()) if stderr_path else "",
            "stderr_warnings_path": "",
            "stderr_warning_count": 0,
            "nonfatal_warnings": [],
        }
        early_success_path = (
            Path(early_success_file_path).resolve()
            if early_success_file_path
            else None
        )
        early_absent_path = (
            Path(early_success_absent_path).resolve()
            if early_success_absent_path
            else None
        )
        if early_success_path is not None:
            result.update(
                {
                    "early_success_artifact_path": str(early_success_path),
                    "early_success_artifact_present": False,
                    "early_success_artifact_size": 0,
                    "early_success_absent_path": str(early_absent_path)
                    if early_absent_path is not None
                    else "",
                    "early_success_min_bytes": max(
                        1,
                        int(early_success_min_bytes),
                    ),
                    "early_success_quiescence_seconds": max(
                        0.0,
                        float(early_success_quiescence_seconds),
                    ),
                    "early_success_poll_seconds": max(
                        0.05,
                        float(early_success_poll_seconds),
                    ),
                }
            )
        if dry_run:
            return result

        stdin_bytes = (
            str(stdin_text or "").encode("utf-8") if stdin_text is not None else None
        )
        if (
            early_success_path is not None
            or result["startup_timeout_seconds"] is not None
        ):
            return self._run_container_until_exit_or_early_success(
                command=command,
                container_name=container_name,
                cidfile_path=container_tracking_path,
                timeout_seconds=timeout_seconds,
                stdin_bytes=stdin_bytes,
                stdout_path=stdout_path,
                stderr_path=stderr_path,
                result=result,
                early_success_path=early_success_path,
                early_absent_path=early_absent_path,
                startup_timeout_seconds=result["startup_timeout_seconds"],
            )
        try:
            completed = subprocess.run(
                command,
                text=False,
                input=stdin_bytes,
                capture_output=True,
                timeout=float(timeout_seconds),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            self._cleanup_tracked_container(
                container_name=container_name,
                cidfile_path=container_tracking_path,
            )
            stdout_text = self._decode_subprocess_stream(exc.stdout)
            stderr_text = self._decode_subprocess_stream(exc.stderr)
            actionable_stderr, warning_lines = self._split_nonfatal_stderr_lines(
                stderr_text
            )
            self._persist_stream(
                stdout_path,
                stdout_text,
            )
            self._persist_stream(
                stderr_path,
                actionable_stderr,
            )
            warnings_path = self._persist_warning_sidecar(stderr_path, warning_lines)
            result["stderr_warnings_path"] = warnings_path
            result["stderr_warning_count"] = len(warning_lines)
            result["nonfatal_warnings"] = warning_lines
            result["timed_out"] = True
            result["execution_status"] = "timeout"
            self._cleanup_tracking_file(container_tracking_path)
            return result
        except Exception:
            self._cleanup_tracked_container(
                container_name=container_name,
                cidfile_path=container_tracking_path,
            )
            self._cleanup_tracking_file(container_tracking_path)
            raise

        stdout_text = self._decode_subprocess_stream(completed.stdout)
        stderr_text = self._decode_subprocess_stream(completed.stderr)
        actionable_stderr, warning_lines = self._split_nonfatal_stderr_lines(
            stderr_text
        )
        self._persist_stream(
            stdout_path,
            stdout_text,
        )
        self._persist_stream(
            stderr_path,
            actionable_stderr,
        )
        warnings_path = self._persist_warning_sidecar(stderr_path, warning_lines)
        result["stderr_warnings_path"] = warnings_path
        result["stderr_warning_count"] = len(warning_lines)
        result["nonfatal_warnings"] = warning_lines
        result["exit_code"] = int(completed.returncode)
        result["container_started"] = self._container_start_confirmed(
            container_tracking_path
        )
        result["execution_status"] = (
            "completed" if completed.returncode == 0 else "failed"
        )
        if not remove_container:
            self._cleanup_tracked_container(
                container_name=container_name,
                cidfile_path=container_tracking_path,
            )
        self._cleanup_tracking_file(container_tracking_path)
        return result

    def _run_container_until_exit_or_early_success(
        self,
        *,
        command: list[str],
        container_name: str | None,
        cidfile_path: Path | None,
        timeout_seconds: int | float,
        stdin_bytes: bytes | None,
        stdout_path: Any | None,
        stderr_path: Any | None,
        result: dict[str, Any],
        early_success_path: Path | None,
        early_absent_path: Path | None,
        startup_timeout_seconds: int | float | None,
    ) -> dict[str, Any]:
        # A stalled Docker CLI may not consume its inherited stdin until the
        # daemon creates the container.  Writing a large prompt through a PIPE
        # inside communicate(input=...) can then block before communicate's
        # timeout is observed.  Spool the prompt first and give Docker a file
        # handle so the monitoring loop remains able to enforce CID startup.
        with tempfile.TemporaryFile(mode="w+b") as stdin_file:
            if stdin_bytes is not None:
                stdin_file.write(stdin_bytes)
                stdin_file.seek(0)
            process = subprocess.Popen(
                command,
                text=False,
                stdin=stdin_file if stdin_bytes is not None else None,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            deadline = time.monotonic() + max(0.05, float(timeout_seconds))
            startup_deadline = (
                time.monotonic() + max(0.05, float(startup_timeout_seconds))
                if startup_timeout_seconds is not None
                else None
            )
            stable_snapshot: tuple[int, int] | None = None
            stable_since = 0.0
            poll_seconds = float(result.get("early_success_poll_seconds", 1.0))
            quiescence_seconds = float(
                result.get("early_success_quiescence_seconds", 5.0)
            )
            min_bytes = int(result.get("early_success_min_bytes", 1))
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._cleanup_tracked_container(
                        container_name=container_name,
                        cidfile_path=cidfile_path,
                    )
                    stdout_data, stderr_data = self._communicate_after_container_stop(
                        process
                    )
                    self._finalize_container_streams(
                        result=result,
                        stdout_path=stdout_path,
                        stderr_path=stderr_path,
                        stdout_data=stdout_data,
                        stderr_data=stderr_data,
                        execution_status="timeout",
                        timed_out=True,
                        exit_code=process.returncode,
                    )
                    self._cleanup_tracking_file(cidfile_path)
                    return result
                try:
                    stdout_data, stderr_data = process.communicate(
                        timeout=min(poll_seconds, remaining),
                    )
                except subprocess.TimeoutExpired:
                    now = time.monotonic()
                    if not bool(result.get("container_started", False)):
                        result["container_started"] = self._container_start_confirmed(
                            cidfile_path
                        )
                    if (
                        startup_deadline is not None
                        and not bool(result.get("container_started", False))
                        and now >= startup_deadline
                    ):
                        try:
                            process.kill()
                        except OSError:
                            pass
                        stdout_data, stderr_data = self._communicate_after_container_stop(
                            process
                        )
                        result["startup_timed_out"] = True
                        self._finalize_container_streams(
                            result=result,
                            stdout_path=stdout_path,
                            stderr_path=stderr_path,
                            stdout_data=stdout_data,
                            stderr_data=stderr_data,
                            execution_status="startup_timeout",
                            timed_out=True,
                            exit_code=process.returncode,
                        )
                        self._cleanup_tracking_file(cidfile_path)
                        return result
                    if early_success_path is None:
                        continue
                    snapshot = self._early_success_snapshot(
                        early_success_path,
                        absent_path=early_absent_path,
                        min_bytes=min_bytes,
                    )
                    now = time.monotonic()
                    if snapshot is None:
                        stable_snapshot = None
                        stable_since = 0.0
                        continue
                    if snapshot != stable_snapshot:
                        stable_snapshot = snapshot
                        stable_since = now
                        if quiescence_seconds > 0:
                            continue
                    if now - stable_since < quiescence_seconds:
                        continue
                    self._cleanup_tracked_container(
                        container_name=container_name,
                        cidfile_path=cidfile_path,
                    )
                    stdout_data, stderr_data = self._communicate_after_container_stop(
                        process
                    )
                    result["early_success_artifact_present"] = True
                    result["early_success_artifact_size"] = int(snapshot[0])
                    self._finalize_container_streams(
                        result=result,
                        stdout_path=stdout_path,
                        stderr_path=stderr_path,
                        stdout_data=stdout_data,
                        stderr_data=stderr_data,
                        execution_status="early_success_artifact_ready",
                        timed_out=False,
                        exit_code=process.returncode,
                    )
                    self._cleanup_tracking_file(cidfile_path)
                    return result
                else:
                    if not bool(result.get("container_started", False)):
                        result["container_started"] = self._container_start_confirmed(
                            cidfile_path
                        )
                    self._finalize_container_streams(
                        result=result,
                        stdout_path=stdout_path,
                        stderr_path=stderr_path,
                        stdout_data=stdout_data,
                        stderr_data=stderr_data,
                        execution_status="completed"
                        if int(process.returncode or 0) == 0
                        else "failed",
                        timed_out=False,
                        exit_code=int(process.returncode or 0),
                    )
                    if not bool("--rm" in command):
                        self._cleanup_tracked_container(
                            container_name=container_name,
                            cidfile_path=cidfile_path,
                        )
                    self._cleanup_tracking_file(cidfile_path)
                    return result

    @staticmethod
    def _container_start_confirmed(cidfile_path: Path | None) -> bool:
        if cidfile_path is None:
            return False
        try:
            return bool(cidfile_path.read_text(encoding="utf-8").strip())
        except OSError:
            return False

    @staticmethod
    def _early_success_snapshot(
        path: Path,
        *,
        absent_path: Path | None,
        min_bytes: int,
    ) -> tuple[int, int] | None:
        if absent_path is not None and absent_path.exists():
            return None
        try:
            stat_result = path.stat()
        except OSError:
            return None
        if not path.is_file():
            return None
        size = int(stat_result.st_size)
        if size < max(1, int(min_bytes)):
            return None
        return size, int(stat_result.st_mtime_ns)

    @staticmethod
    def _communicate_after_container_stop(
        process: subprocess.Popen,
    ) -> tuple[Any | None, Any | None]:
        try:
            return process.communicate(timeout=20.0)
        except subprocess.TimeoutExpired:
            process.kill()
            return process.communicate()

    def _finalize_container_streams(
        self,
        *,
        result: dict[str, Any],
        stdout_path: Any | None,
        stderr_path: Any | None,
        stdout_data: Any | None,
        stderr_data: Any | None,
        execution_status: str,
        timed_out: bool,
        exit_code: int | None,
    ) -> None:
        stdout_text = self._decode_subprocess_stream(stdout_data)
        stderr_text = self._decode_subprocess_stream(stderr_data)
        actionable_stderr, warning_lines = self._split_nonfatal_stderr_lines(
            stderr_text
        )
        self._persist_stream(stdout_path, stdout_text)
        self._persist_stream(stderr_path, actionable_stderr)
        warnings_path = self._persist_warning_sidecar(stderr_path, warning_lines)
        result["stderr_warnings_path"] = warnings_path
        result["stderr_warning_count"] = len(warning_lines)
        result["nonfatal_warnings"] = warning_lines
        result["exit_code"] = exit_code
        result["timed_out"] = bool(timed_out)
        result["execution_status"] = str(execution_status or "failed")

    @staticmethod
    def host_path_to_container_path(
        path: Any,
        *,
        project_root: Any | None = None,
    ) -> str:
        resolved_project_root = _resolve_project_root(project_root)
        resolved_path = Path(path).resolve()
        try:
            relative = resolved_path.relative_to(resolved_project_root)
        except ValueError:
            return str(resolved_path).replace("\\", "/")
        return "/workspace/project/" + str(relative).replace("\\", "/")

    @staticmethod
    def container_path_to_host_path(
        path: Any,
        *,
        project_root: Any | None = None,
    ) -> Path:
        resolved_project_root = _resolve_project_root(project_root)
        normalized = str(path or "").strip().replace("\\", "/")
        if not normalized:
            return resolved_project_root
        if normalized == "/workspace/project":
            return resolved_project_root
        prefix = "/workspace/project/"
        if normalized.startswith(prefix):
            relative = normalized[len(prefix):]
            return (resolved_project_root / relative).resolve()
        return Path(normalized).resolve()

    @staticmethod
    def _persist_stream(path: Any | None, text: str) -> None:
        if not path:
            return
        target = Path(path).resolve()
        atomic_write_text(target, str(text or ""), encoding="utf-8")

    @staticmethod
    def _decode_subprocess_stream(value: Any | None) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        if isinstance(value, bytes):
            preferred_encoding = str(
                locale.getpreferredencoding(False) or ""
            ).strip()
            for encoding in ("utf-8", preferred_encoding):
                if not encoding:
                    continue
                try:
                    return value.decode(encoding)
                except UnicodeDecodeError:
                    continue
            return value.decode("utf-8", errors="replace")
        return str(value)

    @classmethod
    def _split_nonfatal_stderr_lines(cls, text: str) -> tuple[str, list[str]]:
        warning_lines: list[str] = []
        actionable_lines: list[str] = []
        for line in str(text or "").splitlines():
            stripped_line = line.strip()
            if stripped_line and any(
                pattern.match(stripped_line)
                for pattern in cls._NONFATAL_STDERR_PATTERNS
            ):
                warning_lines.append(stripped_line)
                continue
            actionable_lines.append(line)
        actionable_text = "\n".join(actionable_lines)
        if actionable_text and str(text or "").endswith("\n"):
            actionable_text += "\n"
        return actionable_text, warning_lines

    @staticmethod
    def _persist_warning_sidecar(
        stderr_path: Any | None,
        warning_lines: list[str],
    ) -> str:
        if not stderr_path or not warning_lines:
            return ""
        target = Path(stderr_path).resolve()
        warnings_path = target.with_name("stderr_warnings.txt")
        atomic_write_text(
            warnings_path,
            "\n".join(str(item).strip() for item in warning_lines if str(item).strip())
            + "\n",
            encoding="utf-8",
        )
        return str(warnings_path)

    @staticmethod
    def _create_container_tracking_path(
        *,
        stderr_path: Any | None = None,
    ) -> Path:
        tracking_dir = (
            Path(stderr_path).resolve().parent
            if stderr_path
            else Path(tempfile.gettempdir()).resolve()
        )
        tracking_dir.mkdir(parents=True, exist_ok=True)
        fd, raw_path = tempfile.mkstemp(
            prefix="codex_docker_",
            suffix=".cid",
            dir=str(tracking_dir),
        )
        os.close(fd)
        path = Path(raw_path)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return path

    @staticmethod
    def _cleanup_tracking_file(path: Path | None) -> None:
        if not isinstance(path, Path):
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            return

    def _cleanup_tracked_container(
        self,
        *,
        container_name: str | None,
        cidfile_path: Path | None,
    ) -> None:
        cleanup_target = self._resolve_cleanup_target(
            container_name=container_name,
            cidfile_path=cidfile_path,
        )
        if not cleanup_target:
            return
        self._run_cleanup_command(["stop", cleanup_target])
        self._run_cleanup_command(["rm", "-f", cleanup_target])

    @staticmethod
    def _resolve_cleanup_target(
        *,
        container_name: str | None,
        cidfile_path: Path | None,
    ) -> str:
        normalized_container_name = str(container_name or "").strip()
        if normalized_container_name:
            return normalized_container_name
        if not isinstance(cidfile_path, Path) or not cidfile_path.exists():
            return ""
        try:
            return str(cidfile_path.read_text(encoding="utf-8")).strip()
        except OSError:
            return ""

    def _run_cleanup_command(
        self,
        command_parts: list[str] | tuple[str, ...],
    ) -> None:
        command = [*self.binary_parts, *[str(item) for item in command_parts if str(item).strip()]]
        if len(command) <= len(self.binary_parts):
            return
        try:
            subprocess.run(
                command,
                text=False,
                capture_output=True,
                timeout=30.0,
                check=False,
            )
        except Exception:
            return

    @classmethod
    def sanitize_persisted_env_mapping(
        cls,
        env: dict[str, Any] | None,
    ) -> dict[str, str]:
        payload = env if isinstance(env, dict) else {}
        sanitized: dict[str, str] = {}
        for key, value in payload.items():
            key_text = str(key or "").strip()
            if not key_text:
                continue
            value_text = str(value or "")
            sanitized[key_text] = (
                value_text
                if cls._should_preserve_env_value(key_text)
                else "<redacted>"
            )
        return sanitized

    @classmethod
    def _sanitize_persisted_command(
        cls,
        command: list[str] | tuple[str, ...],
    ) -> list[str]:
        sanitized: list[str] = []
        items = list(command) if isinstance(command, (list, tuple)) else []
        index = 0
        while index < len(items):
            item = str(items[index])
            sanitized.append(item)
            if item == "-e" and index + 1 < len(items):
                sanitized.append(
                    cls._sanitize_env_assignment_text(str(items[index + 1]))
                )
                index += 2
                continue
            index += 1
        return sanitized

    @classmethod
    def _sanitize_env_assignment_text(cls, text: str) -> str:
        key_text, separator, value_text = str(text or "").partition("=")
        if not separator:
            return key_text
        if cls._should_preserve_env_value(key_text):
            return f"{key_text}={value_text}"
        return f"{key_text}=<redacted>"

    @classmethod
    def _should_preserve_env_value(cls, key: str) -> bool:
        normalized_key = str(key or "").strip().upper()
        if not normalized_key:
            return False
        if normalized_key in cls._PERSIST_RAW_ENV_KEYS:
            return True
        return normalized_key.endswith(("_PATH", "_DIR", "_ROOT"))
