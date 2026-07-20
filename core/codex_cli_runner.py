from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from jsonschema import ValidationError, validate

from core.atomic_persistence import atomic_write_json, atomic_write_text
from core.codex_schema_registry import load_json_schema


class CodexCliRunner:
    def __init__(
        self,
        *,
        binary_parts: list[str] | tuple[str, ...] | None = None,
    ) -> None:
        self.binary_parts = list(binary_parts or ["codex"])

    def build_exec_command(
        self,
        *,
        working_dir: Any,
        output_schema_path: Any | None,
        final_output_path: Any,
        sandbox: str = "workspace-write",
        ask_for_approval: str = "never",
        model: Any | None = None,
        emit_json_events: bool = True,
        config_overrides: dict[str, Any] | list[str] | tuple[str, ...] | None = None,
        extra_args: list[str] | tuple[str, ...] | None = None,
    ) -> list[str]:
        normalized_working_dir = self._normalize_working_dir_path(working_dir)
        normalized_schema_path = (
            self._normalize_command_path(output_schema_path)
            if output_schema_path
            else ""
        )
        normalized_final_output_path = self._normalize_command_path(final_output_path)
        normalized_sandbox = str(sandbox or "workspace-write").strip().lower()
        command = [
            *self._resolved_binary_parts(),
            "exec",
            "--cd",
            normalized_working_dir,
            "--skip-git-repo-check",
        ]
        if normalized_schema_path:
            command.extend(["--output-schema", normalized_schema_path])
        if normalized_sandbox != "danger-full-access":
            command[4:4] = [
                "--sandbox",
                normalized_sandbox or "workspace-write",
            ]
        normalized_model = str(model or "").strip()
        if normalized_model:
            command.extend(["--model", normalized_model])
        for override in self._normalize_config_overrides(config_overrides):
            command.extend(["-c", override])
        if normalized_sandbox == "danger-full-access":
            command.append("--dangerously-bypass-approvals-and-sandbox")
        elif str(ask_for_approval or "never").strip().lower() == "never":
            command.append("--full-auto")
        if emit_json_events:
            command.append("--json")
        if extra_args:
            command.extend(str(item) for item in extra_args if str(item).strip())
        command.extend(
            [
                "-o",
                normalized_final_output_path,
                "-",
            ]
        )
        return command

    def run_exec(
        self,
        *,
        prompt: str,
        working_dir: Any,
        output_schema_path: Any | None,
        final_output_path: Any,
        sandbox: str = "workspace-write",
        ask_for_approval: str = "never",
        model: Any | None = None,
        emit_json_events: bool = True,
        config_overrides: dict[str, Any] | list[str] | tuple[str, ...] | None = None,
        extra_args: list[str] | tuple[str, ...] | None = None,
        timeout_seconds: int | float = 300,
        events_output_path: Any | None = None,
        stdout_path: Any | None = None,
        stderr_path: Any | None = None,
        parsed_output_path: Any | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        working_dir_path = Path(working_dir).resolve()
        command_working_dir_path = working_dir_path
        subst_drive = ""
        if not dry_run:
            command_working_dir_path, subst_drive = self._prepare_working_dir_for_command(
                working_dir_path
            )
        schema_path = Path(output_schema_path).resolve() if output_schema_path else None
        final_message_path = Path(final_output_path).resolve()
        command = self.build_exec_command(
            working_dir=command_working_dir_path,
            output_schema_path=schema_path,
            final_output_path=final_message_path,
            sandbox=sandbox,
            ask_for_approval=ask_for_approval,
            model=model,
            emit_json_events=emit_json_events,
            config_overrides=config_overrides,
            extra_args=extra_args,
        )

        result: dict[str, Any] = {
            "schema_version": "codex_cli_runner_result_v1",
            "command": list(command),
            "working_dir": str(working_dir_path),
            "command_working_dir": str(command_working_dir_path),
            "output_schema_path": str(schema_path) if schema_path is not None else "",
            "final_output_path": str(final_message_path),
            "events_output_path": str(Path(events_output_path).resolve()) if events_output_path else "",
            "stdout_path": str(Path(stdout_path).resolve()) if stdout_path else "",
            "stderr_path": str(Path(stderr_path).resolve()) if stderr_path else "",
            "parsed_output_path": str(Path(parsed_output_path).resolve()) if parsed_output_path else "",
            "exit_code": None,
            "timed_out": False,
            "schema_valid": False,
            "validation_error": "",
            "final_output_present": False,
            "execution_status": "dry_run" if dry_run else "pending",
        }

        if dry_run:
            return result

        working_dir_path.mkdir(parents=True, exist_ok=True)
        final_message_path.parent.mkdir(parents=True, exist_ok=True)
        if events_output_path:
            Path(events_output_path).resolve().parent.mkdir(parents=True, exist_ok=True)
        if stdout_path:
            Path(stdout_path).resolve().parent.mkdir(parents=True, exist_ok=True)
        if stderr_path:
            Path(stderr_path).resolve().parent.mkdir(parents=True, exist_ok=True)
        if parsed_output_path:
            Path(parsed_output_path).resolve().parent.mkdir(parents=True, exist_ok=True)

        try:
            try:
                completed = subprocess.run(
                    command,
                    input=str(prompt or ""),
                    text=True,
                    encoding="utf-8",
                    capture_output=True,
                    timeout=float(timeout_seconds),
                    cwd=str(working_dir_path),
                    check=False,
                )
            finally:
                self._remove_windows_subst_alias(subst_drive)
        except subprocess.TimeoutExpired as exc:
            stdout_text = str(exc.stdout or "")
            stderr_text = str(exc.stderr or "")
            self._persist_stream(stdout_path, stdout_text)
            self._persist_stream(stderr_path, stderr_text)
            self._persist_stream(events_output_path, stdout_text)
            result["timed_out"] = True
            result["execution_status"] = "timeout"
            result["exit_code"] = None
            recovery_result = self.recover_output_from_streams(
                output_schema_path=schema_path,
                final_output_path=final_message_path,
                parsed_output_path=parsed_output_path,
                events_output_path=events_output_path,
                stdout_path=stdout_path,
            )
            if recovery_result.get("recovered", False):
                result.update(recovery_result)
                result["execution_status"] = "completed"
            else:
                result.update(
                    self._classify_codex_backend_failure(
                        stdout_text=stdout_text,
                        stderr_text=stderr_text,
                    )
                )
            return result

        stdout_text = str(completed.stdout or "")
        stderr_text = str(completed.stderr or "")
        self._persist_stream(stdout_path, stdout_text)
        self._persist_stream(stderr_path, stderr_text)
        self._persist_stream(events_output_path, stdout_text)

        result["exit_code"] = int(completed.returncode)

        validation_result = self.validate_existing_output(
            output_schema_path=schema_path,
            final_output_path=final_message_path,
            parsed_output_path=parsed_output_path,
        )
        if (
            not bool(validation_result.get("schema_valid", False))
            and (
                not bool(validation_result.get("final_output_present", False))
                or bool(validation_result.get("final_output_empty", False))
            )
        ):
            recovery_result = self.recover_output_from_streams(
                output_schema_path=schema_path,
                final_output_path=final_message_path,
                parsed_output_path=parsed_output_path,
                events_output_path=events_output_path,
                stdout_path=stdout_path,
            )
            if recovery_result.get("recovered", False):
                validation_result = recovery_result
        result.update(validation_result)
        if not bool(result.get("schema_valid", False)):
            backend_failure = self._classify_codex_backend_failure(
                stdout_text=stdout_text,
                stderr_text=stderr_text,
            )
            if backend_failure:
                result.update(backend_failure)
        if validation_result["schema_valid"]:
            result["execution_status"] = (
                "completed" if completed.returncode == 0 else "failed"
            )
        return result

    def validate_existing_output(
        self,
        *,
        output_schema_path: Any | None,
        final_output_path: Any,
        parsed_output_path: Any | None = None,
    ) -> dict[str, Any]:
        schema_path = Path(output_schema_path).resolve() if output_schema_path else None
        final_message_path = Path(final_output_path).resolve()
        result = {
            "schema_valid": False,
            "validation_error": "",
            "final_output_present": False,
            "final_output_empty": False,
            "execution_status": "pending",
        }
        if not final_message_path.exists():
            result["execution_status"] = "failed"
            result["validation_error"] = "final_output_missing"
            return result

        result["final_output_present"] = True
        raw_payload = final_message_path.read_text(encoding="utf-8")
        if not raw_payload.strip():
            result["final_output_empty"] = True
            result["execution_status"] = "failed"
            result["validation_error"] = "final_output_missing"
            return result
        try:
            parsed_output = json.loads(raw_payload)
        except json.JSONDecodeError as exc:
            result["execution_status"] = "schema_invalid"
            result["validation_error"] = f"final_output_not_json: {exc}"
            return result
        if not isinstance(parsed_output, dict):
            result["execution_status"] = "schema_invalid"
            result["validation_error"] = "final_output_not_json_object"
            return result

        if schema_path is not None:
            schema_payload = load_json_schema(schema_path)
            try:
                validate(instance=parsed_output, schema=schema_payload)
            except ValidationError as exc:
                result["execution_status"] = "schema_invalid"
                result["validation_error"] = str(exc.message or exc)
                return result

        if parsed_output_path:
            Path(parsed_output_path).resolve().parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(
                Path(parsed_output_path).resolve(),
                parsed_output,
                ensure_ascii=False,
                indent=2,
            )

        result["schema_valid"] = True
        result["execution_status"] = "completed"
        return result

    def recover_output_from_streams(
        self,
        *,
        output_schema_path: Any | None,
        final_output_path: Any,
        parsed_output_path: Any | None = None,
        events_output_path: Any | None = None,
        stdout_path: Any | None = None,
    ) -> dict[str, Any]:
        schema_path = Path(output_schema_path).resolve() if output_schema_path else None
        final_message_path = Path(final_output_path).resolve()
        result = {
            "schema_valid": False,
            "validation_error": "final_output_missing",
            "final_output_present": final_message_path.exists(),
            "final_output_empty": (
                final_message_path.exists()
                and not final_message_path.read_text(
                    encoding="utf-8",
                    errors="replace",
                ).strip()
            ),
            "execution_status": "failed",
            "recovered": False,
            "recovery_source": "",
        }
        schema_payload = load_json_schema(schema_path) if schema_path is not None else None
        recovered_payload: dict[str, Any] = {}
        recovery_source = ""
        for label, candidate_path in (
            ("events_output_path", events_output_path),
            ("stdout_path", stdout_path),
        ):
            if not candidate_path:
                continue
            source_path = Path(candidate_path).resolve()
            if not source_path.exists():
                continue
            payload, source_detail = self._recover_last_valid_payload_from_text(
                source_path.read_text(encoding="utf-8", errors="replace"),
                schema_payload=schema_payload,
            )
            if payload:
                recovered_payload = payload
                recovery_source = (
                    f"{label}:{source_detail}" if source_detail else str(label)
                )
        if not recovered_payload:
            return result

        final_message_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(
            final_message_path,
            recovered_payload,
            ensure_ascii=False,
            indent=2,
        )
        validation_result = self.validate_existing_output(
            output_schema_path=schema_path,
            final_output_path=final_message_path,
            parsed_output_path=parsed_output_path,
        )
        result.update(validation_result)
        result["recovered"] = bool(validation_result.get("schema_valid", False))
        result["recovery_source"] = recovery_source
        return result

    @staticmethod
    def _persist_stream(path: Any | None, text: str) -> None:
        if not path:
            return
        target = Path(path).resolve()
        atomic_write_text(target, str(text or ""), encoding="utf-8")

    @classmethod
    def _classify_codex_backend_failure(
        cls,
        *,
        stdout_text: str,
        stderr_text: str,
    ) -> dict[str, str]:
        events_excerpt = cls._codex_events_failure_excerpt(stdout_text)
        stderr_excerpt = cls._compact_excerpt(stderr_text)
        failure_excerpt = events_excerpt or stderr_excerpt
        if not failure_excerpt:
            return {}

        lowered = failure_excerpt.lower()
        reason_prefix = ""
        if (
            "unexpected status 502 bad gateway" in lowered
            or "upstream access forbidden" in lowered
            or "upstream service temporarily unavailable" in lowered
            or ("bad gateway" in lowered and "/responses" in lowered)
        ):
            reason_prefix = "codex_upstream_unavailable"
        elif (
            "401 unauthorized" in lowered
            or "incorrect api key" in lowered
            or "invalid_api_key" in lowered
            or "invalid api key" in lowered
            or "unauthorized" in lowered
        ):
            reason_prefix = "codex_auth_failed"
        elif "model" in lowered and (
            "does not exist" in lowered
            or "do not have access" in lowered
            or "not found" in lowered
            or "not have access" in lowered
        ):
            reason_prefix = "codex_model_unavailable"
        elif (
            "stream disconnected before completion" in lowered
            or "transport error" in lowered
            or "error decoding response body" in lowered
        ):
            reason_prefix = "codex_stream_disconnected"
        if not reason_prefix:
            return {}

        reason = f"{reason_prefix}:{failure_excerpt}"
        return {
            "validation_error": reason,
            "backend_failure_reason": reason,
            "events_failure_excerpt": events_excerpt,
            "stderr_excerpt": stderr_excerpt,
        }

    @classmethod
    def _codex_events_failure_excerpt(cls, text: str, *, limit: int = 900) -> str:
        failure_messages: list[str] = []
        for raw_line in str(text or "").splitlines():
            try:
                event = json.loads(raw_line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            event_type = str(event.get("type", "") or "").strip()
            if event_type not in {"error", "turn.failed"}:
                continue
            message = str(event.get("message", "") or "").strip()
            error_payload = event.get("error", {})
            if not message and isinstance(error_payload, dict):
                message = str(error_payload.get("message", "") or "").strip()
            if message:
                failure_messages.append(message)
        if not failure_messages:
            return ""
        final_message = failure_messages[-1]
        if len(failure_messages) == 1:
            return cls._compact_excerpt(final_message, limit=limit)
        retry_count = max(0, len(failure_messages) - 1)
        return cls._compact_excerpt(
            f"{final_message} (after {retry_count} retry event(s))",
            limit=limit,
        )

    @staticmethod
    def _compact_excerpt(text: str, *, limit: int = 900) -> str:
        excerpt = re.sub(r"\s+", " ", str(text or "")).strip()
        if len(excerpt) <= limit:
            return excerpt
        return excerpt[:limit].rstrip()

    @classmethod
    def _normalize_config_overrides(
        cls,
        config_overrides: dict[str, Any] | list[str] | tuple[str, ...] | None,
    ) -> list[str]:
        if isinstance(config_overrides, dict):
            values = [
                f"{str(key).strip()}={cls._format_config_override_value(value)}"
                for key, value in config_overrides.items()
            ]
        elif isinstance(config_overrides, (list, tuple)):
            values = [str(item or "").strip() for item in config_overrides]
        else:
            values = []
        return [item for item in values if item]

    @staticmethod
    def _format_config_override_value(value: Any) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (int, float)):
            return str(value)
        if isinstance(value, str):
            return json.dumps(value)
        return json.dumps(value, ensure_ascii=False)

    @classmethod
    def _recover_last_schema_valid_payload_from_text(
        cls,
        text: str,
        *,
        schema_payload: dict[str, Any],
    ) -> tuple[dict[str, Any], str]:
        recovered_payload: dict[str, Any] = {}
        recovery_source = ""

        direct_payload = cls._parse_json_object(text)
        if cls._payload_matches_schema(direct_payload, schema_payload):
            recovered_payload = direct_payload
            recovery_source = "full_text"

        for line_number, raw_line in enumerate(str(text or "").splitlines(), start=1):
            line_payload = cls._parse_json_object(raw_line)
            if cls._payload_matches_schema(line_payload, schema_payload):
                recovered_payload = line_payload
                recovery_source = f"line:{line_number}"
            nested_payload, nested_source = cls._recover_last_schema_valid_payload_from_value(
                line_payload,
                schema_payload=schema_payload,
                source_prefix=f"line:{line_number}",
            )
            if nested_payload:
                recovered_payload = nested_payload
                recovery_source = nested_source

        return recovered_payload, recovery_source

    @classmethod
    def _recover_last_valid_payload_from_text(
        cls,
        text: str,
        *,
        schema_payload: dict[str, Any] | None,
    ) -> tuple[dict[str, Any], str]:
        if schema_payload is not None:
            return cls._recover_last_schema_valid_payload_from_text(
                text,
                schema_payload=schema_payload,
            )
        recovered_payload: dict[str, Any] = {}
        recovery_source = ""
        direct_payload = cls._parse_json_object(text)
        if direct_payload and not cls._looks_like_codex_event_payload(direct_payload):
            recovered_payload = direct_payload
            recovery_source = "full_text"
        elif direct_payload:
            nested_payload, nested_source = cls._recover_schema_less_payload_from_codex_event(
                direct_payload,
                source_prefix="full_text",
            )
            if nested_payload:
                recovered_payload = nested_payload
                recovery_source = nested_source

        for line_number, raw_line in enumerate(str(text or "").splitlines(), start=1):
            line_payload = cls._parse_json_object(raw_line)
            if not line_payload:
                continue
            if cls._looks_like_codex_event_payload(line_payload):
                nested_payload, nested_source = cls._recover_schema_less_payload_from_codex_event(
                    line_payload,
                    source_prefix=f"line:{line_number}",
                )
                if nested_payload:
                    recovered_payload = nested_payload
                    recovery_source = nested_source
                continue
            if line_payload:
                recovered_payload = line_payload
                recovery_source = f"line:{line_number}"
            nested_payload, nested_source = cls._recover_last_json_payload_from_value(
                line_payload,
                source_prefix=f"line:{line_number}",
            )
            if nested_payload:
                recovered_payload = nested_payload
                recovery_source = nested_source

        return recovered_payload, recovery_source

    @staticmethod
    def _looks_like_codex_event_payload(payload: Any) -> bool:
        if not isinstance(payload, dict):
            return False
        event_type = str(payload.get("type", "") or "").strip()
        if event_type in {
            "thread.started",
            "turn.started",
            "turn.completed",
            "turn.failed",
            "item.started",
            "item.completed",
            "item.failed",
            "error",
        }:
            return True
        return event_type.startswith("item.") or event_type.startswith("turn.")

    @classmethod
    def _recover_schema_less_payload_from_codex_event(
        cls,
        event_payload: dict[str, Any],
        *,
        source_prefix: str,
    ) -> tuple[dict[str, Any], str]:
        item_payload = event_payload.get("item", {})
        candidate_values: list[tuple[str, Any]] = []
        if isinstance(item_payload, dict):
            item_type = str(item_payload.get("type", "") or "").strip()
            if item_type in {"agent_message", "assistant_message", "message"}:
                for field_name in ("aggregated_output", "text", "content", "message"):
                    if field_name in item_payload:
                        candidate_values.append((f"item.{field_name}", item_payload[field_name]))
        event_type = str(event_payload.get("type", "") or "").strip()
        if event_type in {"agent_message", "assistant_message"}:
            for field_name in ("aggregated_output", "text", "content", "message"):
                if field_name in event_payload:
                    candidate_values.append((field_name, event_payload[field_name]))

        recovered_payload: dict[str, Any] = {}
        recovery_source = ""
        for field_name, candidate_value in candidate_values:
            candidate_payload, candidate_source = cls._recover_last_json_payload_from_value(
                candidate_value,
                source_prefix=f"{source_prefix}.{field_name}",
            )
            if candidate_payload:
                recovered_payload = candidate_payload
                recovery_source = candidate_source
        return recovered_payload, recovery_source

    @classmethod
    def _recover_last_schema_valid_payload_from_value(
        cls,
        value: Any,
        *,
        schema_payload: dict[str, Any],
        source_prefix: str,
    ) -> tuple[dict[str, Any], str]:
        recovered_payload: dict[str, Any] = {}
        recovery_source = ""
        if isinstance(value, dict):
            if cls._payload_matches_schema(value, schema_payload):
                recovered_payload = value
                recovery_source = source_prefix
            for key, nested_value in value.items():
                nested_payload, nested_source = cls._recover_last_schema_valid_payload_from_value(
                    nested_value,
                    schema_payload=schema_payload,
                    source_prefix=f"{source_prefix}.{key}",
                )
                if nested_payload:
                    recovered_payload = nested_payload
                    recovery_source = nested_source
            return recovered_payload, recovery_source
        if isinstance(value, list):
            for index, nested_value in enumerate(value):
                nested_payload, nested_source = cls._recover_last_schema_valid_payload_from_value(
                    nested_value,
                    schema_payload=schema_payload,
                    source_prefix=f"{source_prefix}[{index}]",
                )
                if nested_payload:
                    recovered_payload = nested_payload
                    recovery_source = nested_source
            return recovered_payload, recovery_source
        if isinstance(value, str):
            json_payload = cls._parse_json_object(value)
            if cls._payload_matches_schema(json_payload, schema_payload):
                recovered_payload = json_payload
                recovery_source = f"{source_prefix}(json_string)"
            nested_payload, nested_source = cls._recover_last_schema_valid_payload_from_value(
                json_payload,
                schema_payload=schema_payload,
                source_prefix=f"{source_prefix}(json_string)",
            )
            if nested_payload:
                recovered_payload = nested_payload
                recovery_source = nested_source
        return recovered_payload, recovery_source

    @classmethod
    def _recover_last_json_payload_from_value(
        cls,
        value: Any,
        *,
        source_prefix: str,
    ) -> tuple[dict[str, Any], str]:
        recovered_payload: dict[str, Any] = {}
        recovery_source = ""
        if isinstance(value, dict):
            if value:
                recovered_payload = value
                recovery_source = source_prefix
            for key, nested_value in value.items():
                nested_payload, nested_source = cls._recover_last_json_payload_from_value(
                    nested_value,
                    source_prefix=f"{source_prefix}.{key}",
                )
                if nested_payload:
                    recovered_payload = nested_payload
                    recovery_source = nested_source
            return recovered_payload, recovery_source
        if isinstance(value, list):
            for index, nested_value in enumerate(value):
                nested_payload, nested_source = cls._recover_last_json_payload_from_value(
                    nested_value,
                    source_prefix=f"{source_prefix}[{index}]",
                )
                if nested_payload:
                    recovered_payload = nested_payload
                    recovery_source = nested_source
            return recovered_payload, recovery_source
        if isinstance(value, str):
            json_payload = cls._parse_json_object(value)
            if json_payload:
                recovered_payload = json_payload
                recovery_source = f"{source_prefix}(json_string)"
            nested_payload, nested_source = cls._recover_last_json_payload_from_value(
                json_payload,
                source_prefix=f"{source_prefix}(json_string)",
            )
            if nested_payload:
                recovered_payload = nested_payload
                recovery_source = nested_source
        return recovered_payload, recovery_source

    @staticmethod
    def _parse_json_object(text: Any) -> dict[str, Any]:
        stripped = str(text or "").strip()
        if not stripped or not stripped.startswith("{") or not stripped.endswith("}"):
            return {}
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}

    @staticmethod
    def _payload_matches_schema(
        payload: Any,
        schema_payload: dict[str, Any],
    ) -> bool:
        if not isinstance(payload, dict) or not payload:
            return False
        try:
            validate(instance=payload, schema=schema_payload)
        except ValidationError:
            return False
        return True

    def _resolved_binary_parts(self) -> list[str]:
        if not self.binary_parts:
            return []
        resolved_parts = list(self.binary_parts)
        resolved_parts[0] = self._resolve_primary_binary(resolved_parts[0])
        return resolved_parts

    @staticmethod
    def _resolve_primary_binary(value: Any) -> str:
        text = str(value or "").strip()
        if not text:
            return text

        name = Path(text).name.lower()
        if name not in {"codex", "codex.exe"}:
            return text

        sandbox_candidates = [
            Path.home() / ".codex" / ".sandbox-bin" / "codex.exe",
            Path.home() / ".codex" / ".sandbox-bin" / "codex",
        ]
        sandbox_binary = next(
            (candidate for candidate in sandbox_candidates if candidate.exists()),
            None,
        )
        if sandbox_binary is None:
            return text

        candidate_path = Path(text).expanduser()
        if candidate_path.is_absolute():
            return (
                str(sandbox_binary)
                if "windowsapps" in str(candidate_path).lower()
                else text
            )

        resolved = shutil.which(text)
        if not resolved:
            return str(sandbox_binary)
        if "windowsapps" in str(resolved).lower():
            return str(sandbox_binary)
        return text

    def _prepare_working_dir_for_command(self, working_dir_path: Path) -> tuple[Path, str]:
        normalized_path = Path(os.path.abspath(str(working_dir_path)))
        if os.name != "nt" or not self._contains_non_ascii(str(normalized_path)):
            return normalized_path, ""
        drive = self._create_windows_subst_alias(normalized_path)
        if not drive:
            return normalized_path, ""
        return Path(f"{drive}\\"), drive

    @staticmethod
    def _contains_non_ascii(text: str) -> bool:
        return any(ord(char) > 127 for char in str(text or ""))

    @staticmethod
    def _create_windows_subst_alias(target: Path) -> str:
        if os.name != "nt":
            return ""
        for letter in "ZYXWVUTSRQPONMLKJIHGFED":
            drive = f"{letter}:"
            if Path(f"{drive}\\").exists():
                continue
            completed = subprocess.run(
                ["cmd", "/c", "subst", drive, str(target)],
                capture_output=True,
                text=True,
                check=False,
            )
            if completed.returncode == 0:
                return drive
        return ""

    @staticmethod
    def _remove_windows_subst_alias(drive: str) -> None:
        normalized_drive = str(drive or "").strip()
        if os.name != "nt" or not normalized_drive:
            return
        subprocess.run(
            ["cmd", "/c", "subst", normalized_drive, "/D"],
            capture_output=True,
            text=True,
            check=False,
        )

    @staticmethod
    def _normalize_command_path(value: Any) -> str:
        text = str(value or "").strip()
        if text.startswith("/"):
            return text.replace("\\", "/")
        return str(Path(text).resolve())

    @staticmethod
    def _normalize_working_dir_path(value: Any) -> str:
        text = str(value or "").strip()
        if text.startswith("/"):
            return text.replace("\\", "/")
        return os.path.abspath(text)
