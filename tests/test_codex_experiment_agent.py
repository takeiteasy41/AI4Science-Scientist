from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from agents.codex_experiment_agent import CodexExperimentAgent
from agents.experiment_coordinator import ExperimentCoordinator
from agents.supervision_engine import SupervisionEngine
from core.checkpoint import ExperimentCheckpoint
from core.codex_cli_runner import CodexCliRunner
from core.codex_docker_runner import CodexDockerRunner
from core.experiment_artifact_contracts import (
    build_canonical_artifact_paths,
    build_stage_artifact_dir,
    build_stage_evidence_rows_path,
    build_stage_generated_dir,
    build_stage_validation_report_path,
    build_stage_validator_script_path,
)
from core.codex_schema_registry import (
    build_executor_output_schema_path,
    build_reviewer_output_schema_path,
)
from core.codex_run_layout import (
    build_codex_run_host_status_path,
    build_codex_shared_active_executor_session_path,
    build_codex_shared_active_host_run_path,
    build_codex_stage_record_path,
)
from core.experiment_execution_package import (
    EXPERIMENT_EXECUTION_PACKAGE_KEY,
    LEGACY_EXECUTION_INPUT_PACKAGE_KEY,
    build_execution_input_package_mirror,
)
from core.experiment_state_machine import ExperimentStateMachine
from core.settings import ExperimentConfig
from workflows.discovery_loop import DiscoveryWorkflow


def _assert_coordinator_shadow_minimum_state_shape(result: dict) -> None:
    assert result["experiment_backend"] == "codex"
    assert isinstance(result["experiment_id"], str) and result["experiment_id"]
    assert isinstance(result["artifact_scope_id"], str) and result["artifact_scope_id"]

    execution_stage = result["stages"]["execution"]
    failure_taxonomy = execution_stage["failure_taxonomy"]
    artifact_validation = execution_stage["artifact_validation"]
    host_status = execution_stage["host_status"]

    assert execution_stage["current_stage"] == "stage1_basic_validation"
    assert "ready" in artifact_validation
    assert isinstance(artifact_validation["ready"], bool)
    assert isinstance(failure_taxonomy["status_bucket"], str)
    assert isinstance(failure_taxonomy["has_failure"], bool)
    assert isinstance(failure_taxonomy["host_next_action"], str)
    assert isinstance(host_status["run_id"], str) and host_status["run_id"]
    assert host_status["artifact_scope_id"] == execution_stage["artifact_scope_id"]
    assert host_status["current_stage"] == "stage1_basic_validation"
    assert isinstance(host_status["current_stage_context_json"], str)
    assert Path(host_status["current_stage_context_json"]).exists()


def _default_hypothesis_update_proposal(
    *,
    status: str = "no_change",
    proposed_text: str = "No hypothesis update proposed.",
    change_summary: str = "No change proposed in this attempt.",
    rationale: str = "Current evidence does not justify a refined hypothesis proposal.",
) -> dict[str, str]:
    return {
        "status": status,
        "proposed_text": proposed_text,
        "change_summary": change_summary,
        "rationale": rationale,
    }


class _FakeDockerRunner:
    def __init__(self, project_root: Path) -> None:
        self.project_root = project_root.resolve()
        self.preparation_delegate = CodexDockerRunner(binary_parts=["docker"])
        self.last_inner_command: list[str] = []
        self.last_stdin_text: str = ""

    def prepare_role_execution(self, **kwargs):
        kwargs.pop("project_root", None)
        return self.preparation_delegate.prepare_role_execution(
            project_root=self.project_root,
            **kwargs,
        )

    def host_path_to_container_path(self, path, *, project_root=None):
        return CodexDockerRunner.host_path_to_container_path(
            path,
            project_root=project_root or self.project_root,
        )

    def run_container(
        self,
        *,
        image,
        mount_plan,
        inner_command,
        workdir="/workspace/project",
        remove_container=True,
        container_name=None,
        env=None,
        extra_args=None,
        timeout_seconds=900,
        stdin_text=None,
        stdout_path=None,
        stderr_path=None,
        dry_run=False,
    ):
        del image, workdir, remove_container, container_name, env, extra_args, timeout_seconds
        self.last_inner_command = list(inner_command)
        self.last_stdin_text = str(stdin_text or "")
        role = str(mount_plan.get("role", "") or "executor").strip().lower()
        warning_lines = self._build_nonfatal_warnings(role=role, dry_run=dry_run)
        if stdout_path:
            Path(stdout_path).parent.mkdir(parents=True, exist_ok=True)
            Path(stdout_path).write_text('{"event":"completed"}\n', encoding="utf-8")
        if stderr_path:
            Path(stderr_path).parent.mkdir(parents=True, exist_ok=True)
            Path(stderr_path).write_text(
                self._build_stderr_text(
                    role=role,
                    dry_run=dry_run,
                    warning_lines=warning_lines,
                ),
                encoding="utf-8",
            )
        stderr_warnings_path = ""
        if stderr_path and warning_lines:
            warnings_target = Path(stderr_path).with_name("stderr_warnings.txt")
            warnings_target.write_text(
                "\n".join(warning_lines) + "\n",
                encoding="utf-8",
            )
            stderr_warnings_path = str(warnings_target)
        if dry_run:
            return {
                "schema_version": "codex_docker_runner_result_v1",
                "command": list(inner_command),
                "image": "dry-run",
                "exit_code": None,
                "timed_out": False,
                "execution_status": "dry_run",
                "stdout_path": str(stdout_path or ""),
                "stderr_path": str(stderr_path or ""),
                "stderr_warnings_path": stderr_warnings_path,
                "stderr_warning_count": len(warning_lines),
                "nonfatal_warnings": warning_lines,
            }

        output_index = self.last_inner_command.index("-o") + 1
        container_final_output_path = self.last_inner_command[output_index]
        host_final_output_path = Path(
            str(container_final_output_path).replace(
                "/workspace/project",
                str(self.project_root).replace("\\", "/"),
            )
        )
        host_final_output_path.parent.mkdir(parents=True, exist_ok=True)
        payload = (
            self._build_reviewer_output_payload()
            if role == "reviewer"
            else self._build_output_payload()
        )
        host_final_output_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if role != "reviewer":
            self._materialize_output_artifacts(payload)
        return {
            "schema_version": "codex_docker_runner_result_v1",
            "command": list(inner_command),
            "image": "fake-image",
            "exit_code": 0,
            "timed_out": False,
            "execution_status": "completed",
            "stdout_path": str(stdout_path or ""),
            "stderr_path": str(stderr_path or ""),
            "stderr_warnings_path": stderr_warnings_path,
            "stderr_warning_count": len(warning_lines),
            "nonfatal_warnings": warning_lines,
        }

    def _build_output_payload(self) -> dict:
        return {
            "schema_version": "codex_executor_output_v1",
            "stage_name": "stage1_basic_validation",
            "artifact_scope_id": "demo_scope",
            "execution_status": "completed",
            "summary": "Executed stage1.",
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
            "hypothesis_update_proposal": _default_hypothesis_update_proposal(),
        }

    def _build_reviewer_output_payload(self) -> dict:
        return {
            "schema_version": "codex_reviewer_output_v1",
            "stage_name": "stage1_basic_validation",
            "verdict": "pass",
            "summary": "Reviewer confirmed the executable path is hypothesis-faithful for stage1.",
            "reasons": [],
            "blocking_issues": [],
            "required_changes": [],
            "evidence_paths": [
                "/workspace/project/results/demo_scope/stage1/generated/run.py"
            ],
            "review_attempt": 1,
            "review_limit_reached": False,
            "inspected_artifacts": [
                "/workspace/project/results/demo_scope/run_manifest.json"
            ],
            "hypothesis_faithfulness": {
                "status": "passed",
                "reason": "The inspected runnable path matches the claimed stage1 objective.",
            },
            "stage_fit": {
                "status": "passed",
                "reason": "The implementation is appropriate for the current stage gate.",
            },
            "limitations": [],
        }

    def _materialize_output_artifacts(self, payload: dict) -> None:
        del payload

    def _build_stderr_text(
        self,
        *,
        role: str,
        dry_run: bool,
        warning_lines: list[str],
    ) -> str:
        del role, dry_run, warning_lines
        return ""

    def _build_nonfatal_warnings(self, *, role: str, dry_run: bool) -> list[str]:
        del role, dry_run
        return []


class _RuntimeFailureDockerRunner(_FakeDockerRunner):
    def run_container(
        self,
        *,
        image,
        mount_plan,
        inner_command,
        workdir="/workspace/project",
        remove_container=True,
        container_name=None,
        env=None,
        extra_args=None,
        timeout_seconds=900,
        stdin_text=None,
        stdout_path=None,
        stderr_path=None,
        dry_run=False,
    ):
        del image, mount_plan, workdir, remove_container, container_name, env, extra_args, timeout_seconds, stdin_text
        self.last_inner_command = list(inner_command)
        if stdout_path:
            Path(stdout_path).parent.mkdir(parents=True, exist_ok=True)
            Path(stdout_path).write_text("", encoding="utf-8")
        if stderr_path:
            Path(stderr_path).parent.mkdir(parents=True, exist_ok=True)
            Path(stderr_path).write_text("docker timeout", encoding="utf-8")
        return {
            "schema_version": "codex_docker_runner_result_v1",
            "command": list(inner_command),
            "image": "fake-image",
            "exit_code": None,
            "timed_out": True,
            "execution_status": "timeout",
            "stdout_path": str(stdout_path or ""),
            "stderr_path": str(stderr_path or ""),
        }


class _SchemaInvalidDockerRunner(_FakeDockerRunner):
    def _build_output_payload(self) -> dict:
        return {
            "schema_version": "codex_executor_output_v1",
            "stage_name": "stage1_basic_validation",
        }


class _StageArtifactFakeDockerRunner(_FakeDockerRunner):
    def __init__(
        self,
        project_root: Path,
        *,
        executor_artifact_mode: str = "canonical",
    ) -> None:
        super().__init__(project_root)
        self.executor_artifact_mode = executor_artifact_mode

    def _build_output_payload(self) -> dict:
        artifact_scope_id = self._current_artifact_scope_id()
        canonical_paths = build_canonical_artifact_paths(
            include_optional=False,
            artifact_scope_id=artifact_scope_id,
        )
        stage_dir = build_stage_artifact_dir(
            "stage1_basic_validation",
            artifact_scope_id=artifact_scope_id,
        )
        stage_local_paths = {
            "metrics_json": f"{stage_dir}/metrics.json",
            "dataset_manifest_json": f"{stage_dir}/dataset_manifest.json",
            "run_manifest_json": f"{stage_dir}/run_manifest.json",
            "report_md": f"{stage_dir}/report.md",
        }
        artifact_paths = (
            stage_local_paths
            if self.executor_artifact_mode == "stage_local"
            else canonical_paths
        )
        return {
            "schema_version": "codex_executor_output_v1",
            "stage_name": "stage1_basic_validation",
            "artifact_scope_id": artifact_scope_id,
            "execution_status": "completed",
            "summary": "Executed stage1.",
            "files_changed": ["results/demo_scope/stage1/generated/basic_validation.py"],
            "commands_run": ["python run.py"],
            "artifacts": artifact_paths,
            "metrics_observed": {},
            "dataset_provenance": {},
            "limitations": [],
            "requires_repair": False,
            "recommended_next_action": "host_validate_artifacts",
            "hypothesis_update_proposal": _default_hypothesis_update_proposal(),
        }

    def _materialize_output_artifacts(self, payload: dict) -> None:
        del payload
        self._write_stage1_artifacts()

    def _write_stage1_artifacts(self) -> None:
        artifact_scope_id = self._current_artifact_scope_id()
        canonical_paths = build_canonical_artifact_paths(
            include_optional=False,
            artifact_scope_id=artifact_scope_id,
        )
        stage_dir = build_stage_artifact_dir(
            "stage1_basic_validation",
            artifact_scope_id=artifact_scope_id,
        )
        validator_script_path = build_stage_validator_script_path(
            "stage1_basic_validation",
            artifact_scope_id=artifact_scope_id,
        )
        validation_report_path = build_stage_validation_report_path(
            "stage1_basic_validation",
            artifact_scope_id=artifact_scope_id,
        )
        stage_generated_dir = build_stage_generated_dir(
            "stage1_basic_validation",
            artifact_scope_id=artifact_scope_id,
        )
        stage_local_paths = {
            "metrics_json": f"{stage_dir}/metrics.json",
            "dataset_manifest_json": f"{stage_dir}/dataset_manifest.json",
            "run_manifest_json": f"{stage_dir}/run_manifest.json",
            "report_md": f"{stage_dir}/report.md",
        }

        metrics_payload = {"metric": 1.0}
        dataset_manifest = {
            "stage_name": "stage1_basic_validation",
            "stage_artifact_dir": stage_dir,
            "mirrored_to_root": True,
            "canonical_artifact_paths": canonical_paths,
            "data_source": {
                "source": "ai4s_datasets",
                "dataset_name": "protein_structures_small_proxy",
                "dataset_id": "ai4s_datasets::protein_structures_small_proxy",
                "citation": "Local AI4S dataset catalog entry.",
                "is_synthetic": False,
            },
            "is_real_data": True,
        }
        run_manifest = {
            "stage_name": "stage1_basic_validation",
            "stage_artifact_dir": stage_dir,
            "mirrored_to_root": True,
            "canonical_artifact_paths": canonical_paths,
            "package_changes": [],
            "code_entrypoints": [f"{stage_dir}/generated/basic_validation.py"],
            "final_status": "success",
            "validation": {
                "validator_script": validator_script_path,
                "validation_report_path": validation_report_path,
                "validator_status": "passed",
                "validator_exit_code": 0,
            },
        }
        validation_report = {
            "stage_name": "stage1_basic_validation",
            "status": "passed",
            "ok": True,
            "missing": [],
            "invalid": [],
            "schema_errors": [],
            "errors": [],
            "metrics_verified": {"metric": 1.0},
        }

        self._write_host_text(
            validator_script_path,
            "print('validate stage1 artifacts')\n",
        )
        self._write_host_text(
            f"{stage_generated_dir}/basic_validation.py",
            "def main():\n    return 0\n\nif __name__ == '__main__':\n    raise SystemExit(main())\n",
        )
        for artifact_paths in (canonical_paths, stage_local_paths):
            self._write_host_json(artifact_paths["metrics_json"], metrics_payload)
            self._write_host_json(
                artifact_paths["dataset_manifest_json"],
                dataset_manifest,
            )
            self._write_host_json(
                artifact_paths["run_manifest_json"],
                run_manifest,
            )
            self._write_host_text(artifact_paths["report_md"], "# Stage 1 report\n")
        self._write_host_json(validation_report_path, validation_report)

    def _write_host_json(self, container_path: str, payload: dict) -> None:
        host_path = CodexDockerRunner.container_path_to_host_path(
            container_path,
            project_root=self.project_root,
        )
        host_path.parent.mkdir(parents=True, exist_ok=True)
        host_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _write_host_text(self, container_path: str, text: str) -> None:
        host_path = CodexDockerRunner.container_path_to_host_path(
            container_path,
            project_root=self.project_root,
        )
        host_path.parent.mkdir(parents=True, exist_ok=True)
        host_path.write_text(text, encoding="utf-8")

    def _current_artifact_scope_id(self) -> str:
        marker = "Artifact scope id:"
        for line in self.last_stdin_text.splitlines():
            if marker in line:
                return line.split(marker, 1)[1].strip() or "demo_scope"
        return "demo_scope"


class _ReviewerReviseDockerRunner(_StageArtifactFakeDockerRunner):
    def _build_reviewer_output_payload(self) -> dict:
        return {
            "schema_version": "codex_reviewer_output_v1",
            "stage_name": "stage1_basic_validation",
            "verdict": "revise",
            "summary": "Reviewer found the executable path still behaves like a lightweight proxy.",
            "reasons": [
                "The stage1 executable path still looks like a proxy implementation."
            ],
            "blocking_issues": [
                "The stage1 executable path still looks like a proxy implementation."
            ],
            "required_changes": [
                "Revise the runnable stage1 code path until the claimed mechanism actually participates in execution."
            ],
            "evidence_paths": [
                "/workspace/project/results/demo_scope/stage1/generated/run.py"
            ],
            "review_attempt": 1,
            "review_limit_reached": False,
            "inspected_artifacts": [
                "/workspace/project/results/demo_scope/run_manifest.json"
            ],
            "hypothesis_faithfulness": {
                "status": "blocked",
                "reason": "The reviewed code path still looks like a simplified stand-in.",
            },
            "stage_fit": {
                "status": "blocked",
                "reason": "The implementation is not yet faithful enough for this stage gate.",
            },
            "limitations": [],
        }


class _StageArtifactEvidenceRowsFakeDockerRunner(_StageArtifactFakeDockerRunner):
    def _write_stage1_artifacts(self) -> None:
        super()._write_stage1_artifacts()
        artifact_scope_id = self._current_artifact_scope_id()
        evidence_rows_path = build_stage_evidence_rows_path(
            "stage1_basic_validation",
            artifact_scope_id=artifact_scope_id,
        )
        self._write_host_json(
            evidence_rows_path,
            {
                "schema_version": "evidence_rows_v1",
                "stage_name": "stage1_basic_validation",
                "evidence_rows": [
                    {
                        "row_id": "stage1_trial_1",
                        "row_type": "trial_row",
                        "protocol_id": "stage1_trial_protocol",
                        "source_artifact": f"/workspace/project/results/{artifact_scope_id}/metrics.json",
                        "dataset_id": "ai4s_datasets::protein_structures_small_proxy",
                        "metric_name": "metric",
                        "metric_value": 1.0,
                        "target_count": 8,
                        "seed_scope": "single_seed",
                        "uncertainty": "not_estimated",
                    },
                    {
                        "row_id": "stage1_param_1",
                        "row_type": "parameter_row",
                        "protocol_id": "stage1_trial_protocol",
                        "source_artifact": f"/workspace/project/results/{artifact_scope_id}/run_manifest.json",
                        "name": "seed",
                        "value": "7",
                        "host_claimability_tier": "main_text_candidate",
                        "recommended_usage": "main",
                        "promotion_status": "validated_main_candidate",
                        "retain_for_diagnostics": False,
                    },
                    {
                        "row_id": "stage1_limitation_1",
                        "row_type": "limitation_row",
                        "protocol_id": "stage1_trial_protocol",
                        "source_artifact": f"/workspace/project/results/{artifact_scope_id}/report.md",
                        "limitation": "Single-seed Stage 1 validation row.",
                    },
                ],
            },
        )


class _ReviewerMissingOutputDockerRunner(_StageArtifactFakeDockerRunner):
    def run_container(
        self,
        *,
        image,
        mount_plan,
        inner_command,
        workdir="/workspace/project",
        remove_container=True,
        container_name=None,
        env=None,
        extra_args=None,
        timeout_seconds=900,
        stdin_text=None,
        stdout_path=None,
        stderr_path=None,
        dry_run=False,
    ):
        role = str(mount_plan.get("role", "") or "executor").strip().lower()
        if role != "reviewer":
            return super().run_container(
                image=image,
                mount_plan=mount_plan,
                inner_command=inner_command,
                workdir=workdir,
                remove_container=remove_container,
                container_name=container_name,
                env=env,
                extra_args=extra_args,
                timeout_seconds=timeout_seconds,
                stdin_text=stdin_text,
                stdout_path=stdout_path,
                stderr_path=stderr_path,
                dry_run=dry_run,
            )
        del image, workdir, remove_container, container_name, env, extra_args, timeout_seconds
        self.last_inner_command = list(inner_command)
        self.last_stdin_text = str(stdin_text or "")
        if stdout_path:
            Path(stdout_path).parent.mkdir(parents=True, exist_ok=True)
            Path(stdout_path).write_text('{"event":"reviewer_started"}\n', encoding="utf-8")
        if stderr_path:
            Path(stderr_path).parent.mkdir(parents=True, exist_ok=True)
            Path(stderr_path).write_text("", encoding="utf-8")
        return {
            "schema_version": "codex_docker_runner_result_v1",
            "command": list(inner_command),
            "image": "fake-image",
            "exit_code": 0,
            "timed_out": False,
            "execution_status": "completed",
            "stdout_path": str(stdout_path or ""),
            "stderr_path": str(stderr_path or ""),
            "stderr_warnings_path": "",
            "stderr_warning_count": 0,
            "nonfatal_warnings": [],
        }


class _BenignSessionWarningStageArtifactDockerRunner(_StageArtifactFakeDockerRunner):
    def _build_nonfatal_warnings(self, *, role: str, dry_run: bool) -> list[str]:
        del role, dry_run
        return [
            "2026-04-29T06:11:06.724246Z ERROR codex_core::session: "
            "failed to record rollout items: thread "
            "019dd7d4-93c8-7703-82ff-09f4c94c18da not found"
        ]


class _ArtifactReadyTimeoutDockerRunner(_StageArtifactFakeDockerRunner):
    def run_container(
        self,
        *,
        image,
        mount_plan,
        inner_command,
        workdir="/workspace/project",
        remove_container=True,
        container_name=None,
        env=None,
        extra_args=None,
        timeout_seconds=900,
        stdin_text=None,
        stdout_path=None,
        stderr_path=None,
        dry_run=False,
    ):
        role = str(mount_plan.get("role", "") or "executor").strip().lower()
        if role == "reviewer":
            return super().run_container(
                image=image,
                mount_plan=mount_plan,
                inner_command=inner_command,
                workdir=workdir,
                remove_container=remove_container,
                container_name=container_name,
                env=env,
                extra_args=extra_args,
                timeout_seconds=timeout_seconds,
                stdin_text=stdin_text,
                stdout_path=stdout_path,
                stderr_path=stderr_path,
                dry_run=dry_run,
            )
        del image, workdir, remove_container, container_name, env, extra_args, timeout_seconds
        self.last_inner_command = list(inner_command)
        self.last_stdin_text = str(stdin_text or "")
        if stdout_path:
            Path(stdout_path).parent.mkdir(parents=True, exist_ok=True)
            Path(stdout_path).write_text(
                '{"event":"timeout_after_artifacts_ready"}\n',
                encoding="utf-8",
            )
        if stderr_path:
            Path(stderr_path).parent.mkdir(parents=True, exist_ok=True)
            Path(stderr_path).write_text("", encoding="utf-8")
        if dry_run:
            return {
                "schema_version": "codex_docker_runner_result_v1",
                "command": list(inner_command),
                "image": "dry-run",
                "exit_code": None,
                "timed_out": False,
                "execution_status": "dry_run",
                "stdout_path": str(stdout_path or ""),
                "stderr_path": str(stderr_path or ""),
                "stderr_warnings_path": "",
                "stderr_warning_count": 0,
                "nonfatal_warnings": [],
            }
        if role != "reviewer":
            self._write_stage1_artifacts()
        return {
            "schema_version": "codex_docker_runner_result_v1",
            "command": list(inner_command),
            "image": "fake-image",
            "exit_code": None,
            "timed_out": True,
            "execution_status": "timeout",
            "stdout_path": str(stdout_path or ""),
            "stderr_path": str(stderr_path or ""),
            "stderr_warnings_path": "",
            "stderr_warning_count": 0,
            "nonfatal_warnings": [],
        }


class _OverclaimingExecutorDockerRunner(_StageArtifactFakeDockerRunner):
    def _build_output_payload(self) -> dict:
        payload = super()._build_output_payload()
        payload["stage_name"] = "completed"
        payload["summary"] = (
            "Execution finished; stage_transition is approved and completed packaging is ready."
        )
        payload["recommended_next_action"] = "proceed_to_completed_packaging"
        return payload


class _MultiStageLoopDockerRunner(_StageArtifactFakeDockerRunner):
    _STAGE_ORDER = [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ]

    def _current_stage_name(self) -> str:
        marker = "Active stage:"
        for line in self.last_stdin_text.splitlines():
            if marker in line:
                return line.split(marker, 1)[1].strip() or "stage1_basic_validation"
        return "stage1_basic_validation"

    def _build_output_payload(self) -> dict:
        current_stage = self._current_stage_name()
        artifact_scope_id = self._current_artifact_scope_id()
        stage_dir = build_stage_artifact_dir(
            current_stage,
            artifact_scope_id=artifact_scope_id,
        )
        canonical_paths = build_canonical_artifact_paths(
            include_optional=False,
            artifact_scope_id=artifact_scope_id,
        )
        return {
            "schema_version": "codex_executor_output_v1",
            "stage_name": current_stage,
            "artifact_scope_id": artifact_scope_id,
            "execution_status": "completed",
            "summary": f"Executed {current_stage}.",
            "files_changed": [f"results/{artifact_scope_id}/{self._stage_dir_name(current_stage)}/generated/run.py"],
            "commands_run": [f"python {stage_dir}/generated/run.py"],
            "artifacts": canonical_paths,
            "metrics_observed": {},
            "dataset_provenance": {},
            "limitations": [],
            "requires_repair": False,
            "recommended_next_action": "host_validate_artifacts",
            "hypothesis_update_proposal": _default_hypothesis_update_proposal(),
        }

    def _build_reviewer_output_payload(self) -> dict:
        current_stage = self._current_stage_name()
        artifact_scope_id = self._current_artifact_scope_id()
        stage_dir = build_stage_artifact_dir(
            current_stage,
            artifact_scope_id=artifact_scope_id,
        )
        return {
            "schema_version": "codex_reviewer_output_v1",
            "stage_name": current_stage,
            "verdict": "pass",
            "summary": f"Reviewer confirmed the executable path is hypothesis-faithful for {current_stage}.",
            "reasons": [],
            "blocking_issues": [],
            "required_changes": [],
            "evidence_paths": [f"{stage_dir}/generated/run.py"],
            "review_attempt": 1,
            "review_limit_reached": False,
            "inspected_artifacts": [f"{stage_dir}/run_manifest.json"],
            "hypothesis_faithfulness": {
                "status": "passed",
                "reason": f"The inspected runnable path matches the claimed {current_stage} objective.",
            },
            "stage_fit": {
                "status": "passed",
                "reason": f"The implementation is appropriate for the {current_stage} gate.",
            },
            "limitations": [],
        }

    def _materialize_output_artifacts(self, payload: dict) -> None:
        del payload
        self._write_stage_artifacts(self._current_stage_name())

    def _write_stage_artifacts(self, current_stage: str) -> None:
        artifact_scope_id = self._current_artifact_scope_id()
        canonical_paths = build_canonical_artifact_paths(
            include_optional=False,
            artifact_scope_id=artifact_scope_id,
        )
        stage_dir = build_stage_artifact_dir(
            current_stage,
            artifact_scope_id=artifact_scope_id,
        )
        stage_local_paths = {
            "metrics_json": f"{stage_dir}/metrics.json",
            "dataset_manifest_json": f"{stage_dir}/dataset_manifest.json",
            "run_manifest_json": f"{stage_dir}/run_manifest.json",
            "report_md": f"{stage_dir}/report.md",
        }
        validator_script_path = build_stage_validator_script_path(
            current_stage,
            artifact_scope_id=artifact_scope_id,
        )
        validation_report_path = build_stage_validation_report_path(
            current_stage,
            artifact_scope_id=artifact_scope_id,
        )
        metrics_payload = self._metrics_payload(current_stage)
        dataset_manifest = self._dataset_manifest(
            current_stage=current_stage,
            artifact_scope_id=artifact_scope_id,
            canonical_paths=canonical_paths,
            stage_dir=stage_dir,
        )
        run_manifest = self._run_manifest(
            current_stage=current_stage,
            artifact_scope_id=artifact_scope_id,
            canonical_paths=canonical_paths,
            stage_dir=stage_dir,
            validator_script_path=validator_script_path,
            validation_report_path=validation_report_path,
        )

        self._write_host_text(
            f"{stage_dir}/generated/run.py",
            f"print('{current_stage}')\n",
        )
        self._write_host_text(
            validator_script_path,
            f"print('validate {current_stage}')\n",
        )
        if current_stage == "stage2_real_dataset_validation":
            self._write_host_json(
                f"{stage_dir}/dataset_selection_plan.json",
                {
                    "current_stage": current_stage,
                    "selected_source": "ai4s_datasets",
                    "selected_candidate": {
                        "source": "ai4s_datasets",
                        "dataset_name": "protein_structures",
                        "dataset_id": "ai4s_datasets::protein_structures",
                        "citation": "Local AI4S dataset catalog entry.",
                        "is_synthetic": False,
                    },
                },
            )
        for artifact_paths in (canonical_paths, stage_local_paths):
            self._write_host_json(artifact_paths["metrics_json"], metrics_payload)
            self._write_host_json(
                artifact_paths["dataset_manifest_json"],
                dataset_manifest,
            )
            self._write_host_json(
                artifact_paths["run_manifest_json"],
                run_manifest,
            )
            self._write_host_text(
                artifact_paths["report_md"],
                f"# Report for {current_stage}\n",
            )
        self._write_host_json(
            validation_report_path,
            self._validation_report(current_stage, metrics_payload),
        )

    @staticmethod
    def _stage_dir_name(current_stage: str) -> str:
        return {
            "stage1_basic_validation": "stage1",
            "stage2_real_dataset_validation": "stage2",
            "stage3_systematic_tuning": "stage3",
            "stage4_research_exploration": "stage4",
            "stage5_component_ablation": "stage5",
        }.get(current_stage, "stage1")

    @classmethod
    def _metrics_payload(cls, current_stage: str) -> dict:
        metrics_by_stage = {
            "stage1_basic_validation": {"stage_name": current_stage, "metric": 1.0},
            "stage2_real_dataset_validation": {
                "stage_name": current_stage,
                "rmsd_mean": 2.8,
                "baseline_single_rmsd_mean": 5.6,
                "two_state_top1_rmsd_mean": 4.7,
                "two_state_oracle_rmsd_mean": 2.8,
            },
            "stage3_systematic_tuning": {
                "stage_name": current_stage,
                "rmsd_mean": 2.85,
                "baseline_single_rmsd_mean": 5.72,
                "two_state_top1_rmsd_mean": 4.61,
                "two_state_oracle_rmsd_mean": 2.85,
            },
            "stage4_research_exploration": {
                "stage_name": current_stage,
                "rmsd_mean": 30.4,
                "apo_rmsd_mean": 31.2,
                "holo_rmsd_mean": 29.6,
            },
            "stage5_component_ablation": {
                "stage_name": current_stage,
                "rmsd_mean": 0.94,
            },
        }
        return dict(metrics_by_stage[current_stage])

    @staticmethod
    def _dataset_manifest(
        *,
        current_stage: str,
        artifact_scope_id: str,
        canonical_paths: dict[str, str],
        stage_dir: str,
    ) -> dict:
        dataset_name = (
            "protein_structures_small_proxy"
            if current_stage == "stage1_basic_validation"
            else "protein_structures"
        )
        manifest = {
            "stage_name": current_stage,
            "stage_artifact_dir": stage_dir,
            "mirrored_to_root": True,
            "canonical_artifact_paths": dict(canonical_paths),
            "data_source": {
                "source": "ai4s_datasets",
                "dataset_name": dataset_name,
                "dataset_id": f"ai4s_datasets::{dataset_name}",
                "citation": "Local AI4S dataset catalog entry.",
                "is_synthetic": False,
            },
            "is_real_data": True,
        }
        if current_stage == "stage2_real_dataset_validation":
            manifest["selection_helper"] = {
                "plan_output_path": f"{stage_dir}/dataset_selection_plan.json"
            }
        return manifest

    @staticmethod
    def _run_manifest(
        *,
        current_stage: str,
        artifact_scope_id: str,
        canonical_paths: dict[str, str],
        stage_dir: str,
        validator_script_path: str,
        validation_report_path: str,
    ) -> dict:
        stage2_dir = build_stage_artifact_dir(
            "stage2_real_dataset_validation",
            artifact_scope_id=artifact_scope_id,
        )
        if current_stage == "stage1_basic_validation":
            return {
                "stage_name": current_stage,
                "stage_artifact_dir": stage_dir,
                "mirrored_to_root": True,
                "canonical_artifact_paths": dict(canonical_paths),
                "package_changes": [],
                "code_entrypoints": [f"{stage_dir}/generated/run.py"],
                "final_status": "success",
                "validation": {
                    "validator_script": validator_script_path,
                    "validation_report_path": validation_report_path,
                    "validator_status": "passed",
                    "validator_exit_code": 0,
                },
            }
        if current_stage == "stage2_real_dataset_validation":
            return {
                "stage_name": current_stage,
                "stage_artifact_dir": stage_dir,
                "mirrored_to_root": True,
                "canonical_artifact_paths": dict(canonical_paths),
                "package_changes": [],
                "code_entrypoints": [f"{stage_dir}/generated/run.py"],
                "final_status": "success",
                "stage_evidence": {
                    "stage2_artifact_validation": {
                        "validator_script": validator_script_path,
                        "validator_status": "passed",
                        "validator_exit_code": 0,
                        "validation_report_path": validation_report_path,
                    },
                    "hypothesis_faithful_validation": {
                        "status": "passed",
                        "core_hypothesis_components": ["component_a", "component_b"],
                        "executed_components": ["component_a", "component_b"],
                        "missing_critical_components": [],
                        "proxy_or_placeholder_components": [],
                        "evidence": {
                            "entrypoints": [f"{stage_dir}/generated/run.py"],
                            "metrics": ["rmsd_mean"],
                        },
                        "summary": "Stage 2 executed the recorded components on real data.",
                    },
                },
            }
        if current_stage == "stage3_systematic_tuning":
            return {
                "stage_name": current_stage,
                "stage_artifact_dir": stage_dir,
                "mirrored_to_root": True,
                "canonical_artifact_paths": dict(canonical_paths),
                "package_changes": [],
                "code_entrypoints": [f"{stage_dir}/generated/run.py"],
                "final_status": "success",
                "validation": {
                    "validator_script": validator_script_path,
                    "validation_report_path": validation_report_path,
                    "validator_status": "passed",
                    "validator_exit_code": 0,
                },
                "tuning_history": [{"config_name": "baseline", "rmsd_mean": 2.85}],
                "best_config": {"name": "baseline"},
                "baseline_comparison": {
                    "metric_name": "rmsd_mean",
                    "baseline_stage_name": "stage2_real_dataset_validation",
                    "baseline_entrypoint": f"{stage2_dir}/generated/run.py",
                    "baseline_metrics_path": f"{stage2_dir}/metrics.json",
                    "baseline_rmsd_mean": 2.8,
                    "best_tuned_rmsd_mean": 2.85,
                    "absolute_improvement": -0.05,
                    "relative_improvement_fraction": -0.01,
                    "lower_is_better": True,
                    "baseline_origin": "measured_real_experiment",
                    "candidate_origin": "measured_real_experiment",
                    "baseline_run_ref": {
                        "stage_name": "stage2_real_dataset_validation",
                        "artifact_dir": stage2_dir,
                        "metrics_json": f"{stage2_dir}/metrics.json",
                        "entrypoint": f"{stage2_dir}/generated/run.py",
                    },
                    "candidate_run_ref": {
                        "stage_name": current_stage,
                        "artifact_dir": stage_dir,
                        "metrics_json": f"{stage_dir}/metrics.json",
                        "run_manifest_json": f"{stage_dir}/run_manifest.json",
                        "entrypoint": f"{stage_dir}/generated/run.py",
                    },
                },
                "stage_evidence": {
                    "baseline_architecture_source": f"{stage2_dir}/generated/run.py",
                    "baseline_metrics_source": f"{stage2_dir}/metrics.json",
                    "architecture_change": "none",
                    "executed_components": [
                        "component_a",
                        "component_b",
                        "non_architectural_hyperparameter_tuning",
                    ],
                    "runtime_route": {
                        "stage3_owned_entrypoint": f"{stage_dir}/generated/run.py",
                        "invokes_stage2_main": False,
                        "imports_stage2_architecture_module_only": True,
                    },
                    "tuned_knobs_only": ["learning_rate"],
                    "forbidden_architectural_changes_made": False,
                    "baseline_comparison_metric": "rmsd_mean",
                    "baseline_provenance": {
                        "stage_name": "stage2_real_dataset_validation",
                        "entrypoint": f"{stage2_dir}/generated/run.py",
                        "metrics_path": f"{stage2_dir}/metrics.json",
                    },
                },
            }
        if current_stage == "stage4_research_exploration":
            return {
                "stage_name": current_stage,
                "stage_artifact_dir": stage_dir,
                "mirrored_to_root": True,
                "canonical_artifact_paths": dict(canonical_paths),
                "package_changes": [],
                "code_entrypoints": [f"{stage_dir}/generated/run.py"],
                "final_status": "success",
                "validation": {
                    "validator_script": validator_script_path,
                    "validation_report_path": validation_report_path,
                    "validator_status": "passed",
                    "validator_exit_code": 0,
                },
                "stage_evidence": {
                    "exploration_manifest": {
                        "exploration_type": "head_replacement_with_conditional_latent_ensemble",
                        "modification": "stage4 architectural exploration",
                    },
                    "novelty_note": {
                        "summary": "Stage 4 explores a research-oriented modification beyond tuning."
                    },
                    "multi_dataset_validation": {
                        "summary": "broader validation",
                        "rows": [
                            {
                                "dataset_id": "apo_holo_paired_set",
                                "metric_name": "rmsd_mean",
                                "value": 30.4,
                            },
                            {
                                "dataset_id": "protein_structure_aux_set",
                                "metric_name": "rmsd_mean",
                                "value": 32.1,
                            },
                        ],
                    },
                },
            }
        return {
            "stage_name": current_stage,
            "stage_artifact_dir": stage_dir,
            "mirrored_to_root": True,
            "canonical_artifact_paths": dict(canonical_paths),
            "package_changes": [],
            "code_entrypoints": [f"{stage_dir}/generated/run.py"],
            "final_status": "success",
            "validation": {
                "validator_script": validator_script_path,
                "validation_report_path": validation_report_path,
                "validator_status": "passed",
                "validator_exit_code": 0,
            },
            "stage_evidence": {
                "ablation_table": [
                    {
                        "component": "full_model",
                        "rmsd_mean": 0.94,
                        "delta_vs_full": 0.0,
                    }
                ],
                "component_comparison": {
                    "full_model": {
                        "signal": 0.0,
                        "interpretation": "reference variant",
                    }
                },
                "controlled_fairness_check": {
                    "same_dataset": True,
                    "same_budget": True,
                    "summary": "All ablations reuse the same dataset and budget.",
                },
            },
        }

    @staticmethod
    def _validation_report(current_stage: str, metrics_payload: dict) -> dict:
        return {
            "status": "passed",
            "ok": True,
            "stage_name": current_stage,
            "errors": {},
            "missing": [],
            "invalid": [],
            "schema_errors": [],
            "metrics_verified": {
                key: value
                for key, value in metrics_payload.items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            },
        }


class _ReviewerRetryingMultiStageLoopDockerRunner(_MultiStageLoopDockerRunner):
    def __init__(self, project_root: Path) -> None:
        super().__init__(project_root, executor_artifact_mode="canonical")
        self._stage_executor_attempts: dict[str, int] = {}

    @staticmethod
    def _stage_from_prompt_text(prompt_text: str) -> str:
        marker = "Active stage:"
        for line in str(prompt_text or "").splitlines():
            if marker in line:
                return line.split(marker, 1)[1].strip() or "stage1_basic_validation"
        return "stage1_basic_validation"

    def run_container(
        self,
        *,
        image,
        mount_plan,
        inner_command,
        workdir="/workspace/project",
        remove_container=True,
        container_name=None,
        env=None,
        extra_args=None,
        timeout_seconds=900,
        stdin_text=None,
        stdout_path=None,
        stderr_path=None,
        dry_run=False,
    ):
        role = str(mount_plan.get("role", "") or "executor").strip().lower()
        current_stage = self._stage_from_prompt_text(str(stdin_text or ""))
        if role == "executor":
            self._stage_executor_attempts[current_stage] = (
                int(self._stage_executor_attempts.get(current_stage, 0) or 0) + 1
            )
        return super().run_container(
            image=image,
            mount_plan=mount_plan,
            inner_command=inner_command,
            workdir=workdir,
            remove_container=remove_container,
            container_name=container_name,
            env=env,
            extra_args=extra_args,
            timeout_seconds=timeout_seconds,
            stdin_text=stdin_text,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            dry_run=dry_run,
        )

    def _build_output_payload(self) -> dict:
        payload = super()._build_output_payload()
        current_stage = self._current_stage_name()
        attempt = int(self._stage_executor_attempts.get(current_stage, 1) or 1)
        payload["summary"] = f"Executed {current_stage} attempt {attempt}."
        payload["commands_run"] = [
            item + f" --attempt {attempt}" for item in payload["commands_run"]
        ]
        return payload

    def _build_reviewer_output_payload(self) -> dict:
        current_stage = self._current_stage_name()
        attempt = int(self._stage_executor_attempts.get(current_stage, 1) or 1)
        if current_stage == "stage2_real_dataset_validation" and attempt == 1:
            stage_dir = build_stage_artifact_dir(
                current_stage,
                artifact_scope_id=self._current_artifact_scope_id(),
            )
            return {
                "schema_version": "codex_reviewer_output_v1",
                "stage_name": current_stage,
                "verdict": "revise",
                "summary": (
                    "Reviewer found the first stage2 execution incomplete; incorporate "
                    "the requested hypothesis-faithful validation detail and rerun the stage."
                ),
                "reasons": [
                    "Stage2 still needs the requested hypothesis-faithful validation capture before stage exit."
                ],
                "blocking_issues": [
                    "Stage2 still needs the requested hypothesis-faithful validation capture before stage exit."
                ],
                "required_changes": [
                    "Revise the stage2 runnable path and regenerate the validation evidence before re-review."
                ],
                "evidence_paths": [f"{stage_dir}/generated/run.py"],
                "review_attempt": attempt,
                "review_limit_reached": False,
                "inspected_artifacts": [f"{stage_dir}/run_manifest.json"],
                "hypothesis_faithfulness": {
                    "status": "blocked",
                    "reason": "The first real-dataset run still needs one more host-directed revision cycle.",
                },
                "stage_fit": {
                    "status": "blocked",
                    "reason": "The stage2 contract should not advance until the requested rerun lands.",
                },
                "limitations": [],
            }
        payload = super()._build_reviewer_output_payload()
        payload["summary"] = (
            f"Reviewer confirmed the executable path is hypothesis-faithful for "
            f"{current_stage} after attempt {attempt}."
        )
        payload["review_attempt"] = attempt
        payload["review_limit_reached"] = False
        return payload


class _SessionAwareReviewerRetryingMultiStageLoopDockerRunner(
    _ReviewerRetryingMultiStageLoopDockerRunner
):
    def __init__(self, project_root: Path) -> None:
        super().__init__(project_root)
        self.executor_session_starts: list[dict] = []
        self.executor_session_execs: list[dict] = []
        self.executor_session_cleanups: list[str] = []
        self.reviewer_container_runs = 0
        self.unexpected_executor_run_container_calls = 0
        self._session_mount_plans: dict[str, dict] = {}

    def start_session_container(
        self,
        *,
        image,
        mount_plan,
        workdir="/workspace/project",
        container_name,
        env=None,
        extra_args=None,
    ):
        del image, workdir, env, extra_args
        self._session_mount_plans[str(container_name)] = dict(mount_plan)
        self.executor_session_starts.append(
            {
                "container_name": str(container_name),
                "stage_name": str(mount_plan.get("stage_name", "") or ""),
                "executor_session_index": int(
                    mount_plan.get("executor_session_index", 0) or 0
                ),
                "executor_attempt_index": int(
                    mount_plan.get("executor_attempt_index", 0) or 0
                ),
            }
        )
        return {
            "schema_version": "codex_docker_session_start_result_v1",
            "image": "fake-image",
            "container_name": str(container_name),
            "execution_status": "started",
        }

    def run_command_in_session(
        self,
        *,
        container_name,
        inner_command,
        timeout_seconds=900,
        stdin_text=None,
        stdout_path=None,
        stderr_path=None,
        preserve_container_on_timeout=False,
    ):
        del preserve_container_on_timeout
        current_stage = self._stage_from_prompt_text(str(stdin_text or ""))
        self._stage_executor_attempts[current_stage] = (
            int(self._stage_executor_attempts.get(current_stage, 0) or 0) + 1
        )
        self.executor_session_execs.append(
            {
                "container_name": str(container_name),
                "stage_name": current_stage,
            }
        )
        mount_plan = dict(self._session_mount_plans[str(container_name)])
        return _StageArtifactFakeDockerRunner.run_container(
            self,
            image="fake-image",
            mount_plan=mount_plan,
            inner_command=inner_command,
            workdir="/workspace/project",
            remove_container=False,
            container_name=str(container_name),
            env=None,
            extra_args=None,
            timeout_seconds=timeout_seconds,
            stdin_text=stdin_text,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            dry_run=False,
        )

    def cleanup_session_container(self, *, container_name):
        self.executor_session_cleanups.append(str(container_name))
        self._session_mount_plans.pop(str(container_name), None)

    def run_container(
        self,
        *,
        image,
        mount_plan,
        inner_command,
        workdir="/workspace/project",
        remove_container=True,
        container_name=None,
        env=None,
        extra_args=None,
        timeout_seconds=900,
        stdin_text=None,
        stdout_path=None,
        stderr_path=None,
        dry_run=False,
    ):
        role = str(mount_plan.get("role", "") or "executor").strip().lower()
        if role == "reviewer":
            self.reviewer_container_runs += 1
        else:
            self.unexpected_executor_run_container_calls += 1
        return super().run_container(
            image=image,
            mount_plan=mount_plan,
            inner_command=inner_command,
            workdir=workdir,
            remove_container=remove_container,
            container_name=container_name,
            env=env,
            extra_args=extra_args,
            timeout_seconds=timeout_seconds,
            stdin_text=stdin_text,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            dry_run=dry_run,
        )


class _SessionAwareTimeoutRecoveringReviewerRetryingMultiStageLoopDockerRunner(
    _SessionAwareReviewerRetryingMultiStageLoopDockerRunner
):
    def run_command_in_session(
        self,
        *,
        container_name,
        inner_command,
        timeout_seconds=900,
        stdin_text=None,
        stdout_path=None,
        stderr_path=None,
        preserve_container_on_timeout=False,
    ):
        current_stage = self._stage_from_prompt_text(str(stdin_text or ""))
        self._stage_executor_attempts[current_stage] = (
            int(self._stage_executor_attempts.get(current_stage, 0) or 0) + 1
        )
        attempt = int(self._stage_executor_attempts.get(current_stage, 1) or 1)
        self.executor_session_execs.append(
            {
                "container_name": str(container_name),
                "stage_name": current_stage,
            }
        )
        if current_stage == "stage2_real_dataset_validation" and attempt == 1:
            mount_plan = dict(self._session_mount_plans[str(container_name)])
            self.last_stdin_text = str(stdin_text or "")
            self._write_stage_artifacts(current_stage)
            if stdout_path:
                Path(stdout_path).parent.mkdir(parents=True, exist_ok=True)
                Path(stdout_path).write_text(
                    '{"event":"timeout_after_ready_artifacts"}\n',
                    encoding="utf-8",
                )
            if stderr_path:
                Path(stderr_path).parent.mkdir(parents=True, exist_ok=True)
                Path(stderr_path).write_text("", encoding="utf-8")
            return {
                "schema_version": "codex_docker_runner_result_v1",
                "command": list(inner_command),
                "image": "fake-image",
                "container_name": str(container_name),
                "exit_code": None,
                "timed_out": True,
                "execution_status": "timeout",
                "stdout_path": str(stdout_path or ""),
                "stderr_path": str(stderr_path or ""),
                "stderr_warnings_path": "",
                "stderr_warning_count": 0,
                "nonfatal_warnings": [],
                "session_container_preserved_on_timeout": bool(
                    preserve_container_on_timeout
                ),
            }
        mount_plan = dict(self._session_mount_plans[str(container_name)])
        return _StageArtifactFakeDockerRunner.run_container(
            self,
            image="fake-image",
            mount_plan=mount_plan,
            inner_command=inner_command,
            workdir="/workspace/project",
            remove_container=False,
            container_name=str(container_name),
            env=None,
            extra_args=None,
            timeout_seconds=timeout_seconds,
            stdin_text=stdin_text,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            dry_run=False,
        )


class _MissingDependencyAutoRepairDockerRunner(_StageArtifactFakeDockerRunner):
    def __init__(self, project_root: Path, *, missing_module: str = "pydantic") -> None:
        super().__init__(project_root)
        self.missing_module = str(missing_module or "pydantic").strip() or "pydantic"
        self.session_starts: list[dict[str, str]] = []
        self.session_execs: list[list[str]] = []
        self.install_commands: list[list[str]] = []
        self.cleanup_calls: list[str] = []
        self._session_mount_plans: dict[str, dict] = {}
        self._executor_run_count = 0
        self._dependency_installed = False

    @staticmethod
    def _stage_from_prompt_text(prompt_text: str) -> str:
        marker = "Active stage:"
        for line in str(prompt_text or "").splitlines():
            if marker in line:
                return line.split(marker, 1)[1].strip() or "stage1_basic_validation"
        return "stage1_basic_validation"

    def start_session_container(
        self,
        *,
        image,
        mount_plan,
        workdir="/workspace/project",
        container_name,
        env=None,
        extra_args=None,
    ):
        del image, workdir, env, extra_args
        self._session_mount_plans[str(container_name)] = dict(mount_plan)
        self.session_starts.append(
            {
                "container_name": str(container_name),
                "stage_name": str(mount_plan.get("stage_name", "") or ""),
            }
        )
        return {
            "schema_version": "codex_docker_session_start_result_v1",
            "image": "fake-image",
            "container_name": str(container_name),
            "execution_status": "started",
        }

    def run_command_in_session(
        self,
        *,
        container_name,
        inner_command,
        timeout_seconds=900,
        stdin_text=None,
        stdout_path=None,
        stderr_path=None,
        preserve_container_on_timeout=False,
    ):
        del timeout_seconds, preserve_container_on_timeout
        command = [str(item) for item in inner_command]
        self.session_execs.append(command)
        if command[:4] == ["python", "-m", "pip", "install"]:
            self.install_commands.append(command)
            self._dependency_installed = True
            if stdout_path:
                Path(stdout_path).parent.mkdir(parents=True, exist_ok=True)
                Path(stdout_path).write_text("installed\n", encoding="utf-8")
            if stderr_path:
                Path(stderr_path).parent.mkdir(parents=True, exist_ok=True)
                Path(stderr_path).write_text("", encoding="utf-8")
            return {
                "schema_version": "codex_docker_runner_result_v1",
                "command": list(command),
                "image": "fake-image",
                "exit_code": 0,
                "timed_out": False,
                "execution_status": "completed",
                "stdout_path": str(stdout_path or ""),
                "stderr_path": str(stderr_path or ""),
            }

        self.last_inner_command = list(command)
        self.last_stdin_text = str(stdin_text or "")
        self._executor_run_count += 1
        if not self._dependency_installed:
            if stdout_path:
                Path(stdout_path).parent.mkdir(parents=True, exist_ok=True)
                Path(stdout_path).write_text(
                    (
                        "Traceback (most recent call last):\n"
                        f"ModuleNotFoundError: No module named '{self.missing_module}'\n"
                    ),
                    encoding="utf-8",
                )
            if stderr_path:
                Path(stderr_path).parent.mkdir(parents=True, exist_ok=True)
                Path(stderr_path).write_text("", encoding="utf-8")
            return {
                "schema_version": "codex_docker_runner_result_v1",
                "command": list(command),
                "image": "fake-image",
                "exit_code": 1,
                "timed_out": False,
                "execution_status": "failed",
                "stdout_path": str(stdout_path or ""),
                "stderr_path": str(stderr_path or ""),
            }

        mount_plan = dict(self._session_mount_plans[str(container_name)])
        return _StageArtifactFakeDockerRunner.run_container(
            self,
            image="fake-image",
            mount_plan=mount_plan,
            inner_command=inner_command,
            workdir="/workspace/project",
            remove_container=False,
            container_name=str(container_name),
            env=None,
            extra_args=None,
            timeout_seconds=900,
            stdin_text=stdin_text,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            dry_run=False,
        )

    def cleanup_session_container(self, *, container_name):
        self.cleanup_calls.append(str(container_name))
        self._session_mount_plans.pop(str(container_name), None)


class _ExecutorSelfRepairDockerRunner(_StageArtifactFakeDockerRunner):
    def __init__(self, project_root: Path) -> None:
        super().__init__(project_root)
        self.session_starts: list[dict[str, str]] = []
        self.session_execs: list[dict[str, str]] = []
        self.cleanup_calls: list[str] = []
        self._session_mount_plans: dict[str, dict] = {}
        self._executor_run_count = 0
        self.repair_prompts: list[str] = []

    @staticmethod
    def _stage_from_prompt_text(prompt_text: str) -> str:
        marker = "Active stage:"
        for line in str(prompt_text or "").splitlines():
            if marker in line:
                return line.split(marker, 1)[1].strip() or "stage1_basic_validation"
        return "stage1_basic_validation"

    def start_session_container(
        self,
        *,
        image,
        mount_plan,
        workdir="/workspace/project",
        container_name,
        env=None,
        extra_args=None,
    ):
        del image, workdir, env, extra_args
        self._session_mount_plans[str(container_name)] = dict(mount_plan)
        self.session_starts.append(
            {
                "container_name": str(container_name),
                "stage_name": str(mount_plan.get("stage_name", "") or ""),
            }
        )
        return {
            "schema_version": "codex_docker_session_start_result_v1",
            "image": "fake-image",
            "container_name": str(container_name),
            "execution_status": "started",
        }

    def run_command_in_session(
        self,
        *,
        container_name,
        inner_command,
        timeout_seconds=900,
        stdin_text=None,
        stdout_path=None,
        stderr_path=None,
        preserve_container_on_timeout=False,
    ):
        del timeout_seconds, preserve_container_on_timeout
        command = [str(item) for item in inner_command]
        prompt_text = str(stdin_text or "")
        self.session_execs.append(
            {
                "container_name": str(container_name),
                "command": " ".join(command),
            }
        )
        if command[:4] == ["python", "-m", "pip", "install"]:
            raise AssertionError("self-repair path should not use host auto dependency install")

        self.last_inner_command = list(command)
        self.last_stdin_text = prompt_text
        self._executor_run_count += 1
        if self._executor_run_count == 1:
            if stdout_path:
                Path(stdout_path).parent.mkdir(parents=True, exist_ok=True)
                Path(stdout_path).write_text(
                    "Traceback (most recent call last):\nValueError: synthetic runtime failure\n",
                    encoding="utf-8",
                )
            if stderr_path:
                Path(stderr_path).parent.mkdir(parents=True, exist_ok=True)
                Path(stderr_path).write_text("", encoding="utf-8")
            return {
                "schema_version": "codex_docker_runner_result_v1",
                "command": list(command),
                "image": "fake-image",
                "exit_code": 1,
                "timed_out": False,
                "execution_status": "failed",
                "stdout_path": str(stdout_path or ""),
                "stderr_path": str(stderr_path or ""),
            }

        self.repair_prompts.append(prompt_text)
        mount_plan = dict(self._session_mount_plans[str(container_name)])
        return _StageArtifactFakeDockerRunner.run_container(
            self,
            image="fake-image",
            mount_plan=mount_plan,
            inner_command=inner_command,
            workdir="/workspace/project",
            remove_container=False,
            container_name=str(container_name),
            env=None,
            extra_args=None,
            timeout_seconds=900,
            stdin_text=stdin_text,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            dry_run=False,
        )

    def cleanup_session_container(self, *, container_name):
        self.cleanup_calls.append(str(container_name))
        self._session_mount_plans.pop(str(container_name), None)


class _AdoptingResumeDockerRunner(_StageArtifactFakeDockerRunner):
    def __init__(self, project_root: Path) -> None:
        super().__init__(project_root)
        self.executor_run_calls = 0
        self.reviewer_run_calls = 0
        self.cleaned_session_container_names: list[str] = []

    def cleanup_session_container(self, *, container_name):
        self.cleaned_session_container_names.append(str(container_name))

    def run_container(
        self,
        *,
        image,
        mount_plan,
        inner_command,
        workdir="/workspace/project",
        remove_container=True,
        container_name=None,
        env=None,
        extra_args=None,
        timeout_seconds=900,
        stdin_text=None,
        stdout_path=None,
        stderr_path=None,
        dry_run=False,
    ):
        role = str(mount_plan.get("role", "") or "executor").strip().lower()
        if role == "reviewer":
            self.reviewer_run_calls += 1
        else:
            self.executor_run_calls += 1
        return super().run_container(
            image=image,
            mount_plan=mount_plan,
            inner_command=inner_command,
            workdir=workdir,
            remove_container=remove_container,
            container_name=container_name,
            env=env,
            extra_args=extra_args,
            timeout_seconds=timeout_seconds,
            stdin_text=stdin_text,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            dry_run=dry_run,
        )


def _prepare_minimal_repo(tmp_path: Path) -> None:
    for dirname in ("agents", "core", "resources", "scripts", "tools", "workflows"):
        (tmp_path / dirname).mkdir(parents=True, exist_ok=True)
    (tmp_path / "main.py").write_text("print('main')\n", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("experiment: {}\n", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("rules\n", encoding="utf-8")
    (tmp_path / "results").mkdir(exist_ok=True)
    (tmp_path / "experiment_results").mkdir(exist_ok=True)
    datasets_root = tmp_path / "ai4s_datasets"
    datasets_root.mkdir(exist_ok=True)
    (datasets_root / "README.md").write_text("# datasets\n", encoding="utf-8")
    (datasets_root / "dataset_catalog.json").write_text(
        json.dumps(
            {
                "schema_version": "ai4s_dataset_registry_v1",
                "datasets": [
                    {
                        "name": "protein_structures",
                        "dataset_id": "ai4s_datasets::protein_structures",
                        "source": "local:ai4s_datasets/*.pdb",
                        "source_family": "local",
                        "status": "ready",
                        "modality": "3D macromolecular structures (PDB)",
                        "domain_tags": [
                            "protein",
                            "biomolecular_structure",
                            "3d_coordinates",
                            "structural_biology",
                            "small_real_dataset",
                        ],
                        "description": "Local protein structures.",
                        "size": "~1MB",
                        "resolved_paths": [
                            "1AKE.pdb",
                            "1ank.pdb",
                            "2AK2.pdb",
                            "4AKE.pdb",
                            "1cll.pdb",
                        ],
                    }
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    for dataset_name in ("1AKE.pdb", "1ank.pdb", "2AK2.pdb", "4AKE.pdb", "1cll.pdb"):
        (datasets_root / dataset_name).write_text("HEADER    TEST\n", encoding="utf-8")
    for skill_name in (
        "ai4s-experiment-executor",
        "ai4s-implementation-reviewer",
        "ai4s-artifact-contract",
    ):
        skill_root = tmp_path / "codex_skills" / skill_name
        (skill_root / "references").mkdir(parents=True, exist_ok=True)
        (skill_root / "SKILL.md").write_text(
            f"---\nname: {skill_name}\ndescription: demo\n---\n\n# Demo\n",
            encoding="utf-8",
        )
    schema_root = tmp_path / "resources" / "codex_schemas"
    schema_root.mkdir(parents=True, exist_ok=True)
    (schema_root / "executor_output_schema.json").write_text(
        build_executor_output_schema_path().read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (schema_root / "reviewer_output_schema.json").write_text(
        build_reviewer_output_schema_path().read_text(encoding="utf-8"),
        encoding="utf-8",
    )


def test_codex_experiment_agent_skip_execution_returns_dry_run_execution_stage(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "dry_run")

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=True,
    )

    assert result["experiment_backend"] == "codex"
    assert (
        result[EXPERIMENT_EXECUTION_PACKAGE_KEY]["current_stage"]
        == "stage1_basic_validation"
    )
    assert {
        EXPERIMENT_EXECUTION_PACKAGE_KEY: result[EXPERIMENT_EXECUTION_PACKAGE_KEY],
        LEGACY_EXECUTION_INPUT_PACKAGE_KEY: result[
            LEGACY_EXECUTION_INPUT_PACKAGE_KEY
        ],
    } == build_execution_input_package_mirror(
        result[EXPERIMENT_EXECUTION_PACKAGE_KEY]
    )
    assert result["stages"]["execution"]["status"] == "skipped"
    assert result["stages"]["execution"]["docker_result"]["execution_status"] == "dry_run"
    assert result["stages"]["execution"]["codex_cli_plan"]["command"][0] == "codex"
    current_stage_context = result["stages"]["execution"]["current_stage_context"]
    assert current_stage_context["validation_design_review"]["schema_version"] == (
        "validation_design_review_v1"
    )
    validation_design_summary = current_stage_context[
        "validation_design_review_summary"
    ]
    assert current_stage_context["runtime_fingerprint_contract"]["schema_version"] == (
        "runtime_fingerprint_contract_v1"
    )
    assert current_stage_context["runtime_fingerprint_contract"][
        "executor_reported_optional_fields"
    ] == [
        "entrypoint",
        "command_line",
        "model_class",
        "checkpoint_id",
        "resource_degradations_used",
        "resource_degradation_notes",
    ]
    assert (
        validation_design_summary[
            "resource_degradation_allowed_on_scientific_path_if_method_contract_preserved"
        ]
        is True
    )
    assert "avoid_noncritical_large_checkpoint_download" in validation_design_summary[
        "allowed_resource_degradations"
    ]
    assert validation_design_summary["preflight_is_non_claimable"] is True
    assert Path(current_stage_context["validation_design_review_json"]).exists()
    assert Path(current_stage_context["runtime_fingerprint_json"]).exists()
    preseeded_validator_path = Path(
        result["stages"]["execution"]["artifact_layout"]["validator_script_host_path"]
    )

    run_id = result["stages"]["execution"]["run_id"]
    run_root = tmp_path / "experiment_results" / "codex_runs" / run_id
    shared_dir = run_root / "shared"
    stage_dir = run_root / "stages" / "stage1_basic_validation"
    executor_dir = stage_dir / "executor" / "attempt_01"
    reviewer_dir = stage_dir / "reviewer" / "review_01"
    assert not (run_root / "executor").exists()
    assert not (run_root / "reviewer").exists()

    for path in (
        run_root / "host_run_status.json",
        run_root / "run_summary.json",
        stage_dir / "stage_context.json",
        stage_dir / "stage_handoff.json",
        stage_dir / "stage_record.json",
        stage_dir / "transition_gate_snapshot.json",
        stage_dir / "executor_brief.json",
        stage_dir / "dataset_access_policy.json",
        stage_dir / "stage1_dataset_slice_plan.json",
        shared_dir / "artifact_probe_initial.json",
        shared_dir / "artifact_probe_latest.json",
        shared_dir / "artifact_validation_summary.json",
        shared_dir / "materials_ledger.json",
        shared_dir / "resume_policy.json",
        executor_dir / "prompt.txt",
        executor_dir / "output_schema.json",
        reviewer_dir / "input_package.json",
        reviewer_dir / "prompt.txt",
        reviewer_dir / "output_schema.json",
    ):
        assert path.exists()
    assert preseeded_validator_path.exists()
    preseeded_validator_text = preseeded_validator_path.read_text(encoding="utf-8")
    assert "from core.artifact_validator import" not in preseeded_validator_text
    assert "run_manifest_validator_status_not_passed" in preseeded_validator_text

    executor_session_dir = stage_dir / "executor"
    for path in (
        executor_session_dir / "codex_home" / "skills" / "ai4s-experiment-executor" / "SKILL.md",
        executor_session_dir / "codex_home" / "skills" / "ai4s-artifact-contract" / "SKILL.md",
        executor_session_dir / "codex_home" / "skills" / "ai4s-current-run" / "SKILL.md",
        reviewer_dir / "codex_home" / "skills" / "ai4s-implementation-reviewer" / "SKILL.md",
        reviewer_dir / "codex_home" / "skills" / "ai4s-artifact-contract" / "SKILL.md",
        reviewer_dir / "codex_home" / "skills" / "ai4s-current-review" / "SKILL.md",
    ):
        assert path.exists()

    initial_probe = json.loads(
        (shared_dir / "artifact_probe_initial.json").read_text(encoding="utf-8")
    )
    assert initial_probe["ready"] is False
    assert initial_probe["missing"] == [
        "metrics_json",
        "dataset_manifest_json",
        "run_manifest_json",
        "report_md",
    ]

    latest_probe = json.loads(
        (shared_dir / "artifact_probe_latest.json").read_text(encoding="utf-8")
    )
    artifact_validation = json.loads(
        (shared_dir / "artifact_validation_summary.json").read_text(
            encoding="utf-8"
        )
    )
    reviewer_input = json.loads(
        (reviewer_dir / "input_package.json").read_text(encoding="utf-8")
    )
    stage_context = json.loads(
        (stage_dir / "stage_context.json").read_text(encoding="utf-8")
    )
    executor_brief = json.loads(
        (stage_dir / "executor_brief.json").read_text(encoding="utf-8")
    )
    dataset_access_policy = json.loads(
        (stage_dir / "dataset_access_policy.json").read_text(encoding="utf-8")
    )
    stage1_dataset_slice_plan = json.loads(
        (stage_dir / "stage1_dataset_slice_plan.json").read_text(encoding="utf-8")
    )
    resume_policy = json.loads(
        (shared_dir / "resume_policy.json").read_text(encoding="utf-8")
    )
    materials_ledger = json.loads(
        (shared_dir / "materials_ledger.json").read_text(encoding="utf-8")
    )
    host_status = json.loads(
        (run_root / "host_run_status.json").read_text(encoding="utf-8")
    )
    run_summary = json.loads(
        (run_root / "run_summary.json").read_text(encoding="utf-8")
    )

    assert latest_probe["ready"] is False
    assert artifact_validation["ready"] is False
    assert reviewer_input["current_stage"] == "stage1_basic_validation"
    assert reviewer_input["artifact_probe_summary"]["ready"] is False
    assert stage_context["current_stage"] == "stage1_basic_validation"
    assert "input_package" not in stage_context
    assert stage_context["restricted_dataset_network_allowed"] is True
    assert stage_context["restricted_model_network_allowed"] is True
    assert (
        stage_context["public_pretrained_backbone_cache_root"]
        == "/workspace/project/ai4s_datasets/pretrained_backbones"
    )
    assert stage_context["allowed_public_pretrained_backbone_model_ids"] == [
        "facebook/esmfold_v1"
    ]
    assert executor_brief["current_stage"] == "stage1_basic_validation"
    assert executor_brief["restricted_model_network_allowed"] is True
    assert (
        executor_brief["public_pretrained_backbone_cache_root"]
        == "/workspace/project/ai4s_datasets/pretrained_backbones"
    )
    assert (
        executor_brief["validation_design_review_summary"][
            "resource_degradation_allowed_on_scientific_path_if_method_contract_preserved"
        ]
        is True
    )
    assert "avoid_noncritical_large_checkpoint_download" in executor_brief[
        "validation_design_review_summary"
    ]["allowed_resource_degradations"]
    assert executor_brief["critical_constraints"]["max_training_epochs"] == 40
    assert executor_brief["critical_constraints"]["selected_paths"] == [
        "1AKE.pdb",
        "1ank.pdb",
        "2AK2.pdb",
        "4AKE.pdb",
    ]
    assert dataset_access_policy["restricted_dataset_network_allowed"] is True
    assert dataset_access_policy["restricted_model_network_allowed"] is True
    assert stage1_dataset_slice_plan["stage_name"] == "stage1_basic_validation"
    assert stage1_dataset_slice_plan["selection_frozen"] is True
    assert "exact_slice_selection" in stage1_dataset_slice_plan
    assert stage1_dataset_slice_plan["exact_slice_selection"]["selected_paths"] == [
        "1AKE.pdb",
        "1ank.pdb",
        "2AK2.pdb",
        "4AKE.pdb",
    ]
    assert resume_policy["resume_mode"] == "fresh_start"
    assert resume_policy["fresh_container_required"] is True
    assert resume_policy["host_state_reuse"]["workspace_copy"] is False
    assert materials_ledger["current_stage"] == "stage1_basic_validation"
    persisted_execution = run_summary["stages"]["execution"]
    assert "docker_result" not in persisted_execution
    assert persisted_execution["artifact_validation"]["ready"] is False
    assert persisted_execution["implementation_review"] == {}
    assert "artifact_probe_summary" not in persisted_execution
    assert "output_payload" not in persisted_execution["reviewer"]
    assert (
        result["stages"]["execution"]["current_stage_context"]["dataset_registry"][
            "dataset_catalog_path"
        ]
        == "/workspace/project/ai4s_datasets/dataset_catalog.json"
    )
    assert host_status["artifact_probe_status"] == "not_ready"
    assert host_status["artifact_validation_status"] == "not_ready"
    assert host_status["reviewer_status"] == "skeleton_prepared"
    assert (
        result["stages"]["execution"]["codex_cli_plan"]["skill_pack"]["run_skill_dir"]
        .endswith("ai4s-current-run")
    )
    assert (
        result["stages"]["execution"]["reviewer"]["skill_pack"]["review_skill_dir"]
        .endswith("ai4s-current-review")
    )


def test_codex_experiment_agent_dry_run_plan_includes_container_codex_mount_and_env(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "dry_run")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "my-project-base:v1")
    monkeypatch.setattr(ExperimentConfig, "CODEX_MOUNT_HOST_CLI", True)

    fake_codex = tmp_path / "linux_codex"
    fake_rg = tmp_path / "linux_rg"
    fake_codex.write_text("", encoding="utf-8")
    fake_rg.write_text("", encoding="utf-8")

    monkeypatch.setattr(
        "agents.codex_experiment_agent.Config.resolve_model_config",
        lambda *args, **kwargs: {
            "model": "gpt-5.4",
            "api_key": "demo-key",
            "base_url": "https://right.codes/codex/v1",
        },
    )

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        agent,
        "_resolve_container_codex_binary_host_path",
        lambda: str(fake_codex),
    )
    monkeypatch.setattr(
        agent,
        "_resolve_container_rg_binary_host_path",
        lambda: str(fake_rg),
    )

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=True,
    )

    docker_command = result["stages"]["execution"]["docker_result"]["command"]
    cli_plan = result["stages"]["execution"]["codex_cli_plan"]
    joined = " ".join(docker_command)
    codex_home_config = Path(cli_plan["executor_codex_home_dir"]) / "config.toml"
    codex_home_auth = Path(cli_plan["executor_codex_home_dir"]) / "auth.json"

    assert "--entrypoint" in docker_command
    assert "/usr/local/bin/codex" in docker_command
    assert f"{fake_codex}:/usr/local/bin/codex:ro" in joined
    assert f"{fake_rg}:/usr/local/bin/rg:ro" in joined
    assert "OPENAI_API_KEY=demo-key" not in joined
    assert "OPENAI_BASE_URL=https://right.codes/codex/v1" not in joined
    assert "OPENAI_API_KEY=<redacted>" in joined
    assert "OPENAI_BASE_URL=<redacted>" in joined
    assert cli_plan["container_env"]["OPENAI_API_KEY"] == "<redacted>"
    assert cli_plan["container_env"]["OPENAI_BASE_URL"] == "<redacted>"
    assert cli_plan["container_env"]["CODEX_HOME"] == cli_plan["container_codex_home_path"]
    assert codex_home_config.exists()
    codex_home_text = codex_home_config.read_text(encoding="utf-8")
    assert codex_home_auth.exists()
    codex_home_auth_payload = json.loads(codex_home_auth.read_text(encoding="utf-8"))
    assert 'model_provider = "project_provider"' in codex_home_text
    assert 'base_url = "https://right.codes/codex/v1"' in codex_home_text
    assert 'requires_openai_auth = true' in codex_home_text
    assert codex_home_auth_payload["OPENAI_API_KEY"] == "demo-key"
    persisted_payload = json.dumps(result, ensure_ascii=False)
    assert "demo-key" not in persisted_payload
    assert "https://right.codes/codex/v1" not in persisted_payload
    assert cli_plan["container_exec_args"][0] == "exec"
    assert "--full-auto" in cli_plan["container_exec_args"]
    assert "--model" in cli_plan["container_exec_args"]
    assert "gpt-5.4" in cli_plan["container_exec_args"]


def test_codex_experiment_agent_dry_run_plan_uses_image_internal_codex_by_default(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "dry_run")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "ai4s-codex-executor:latest")
    monkeypatch.setattr(ExperimentConfig, "CODEX_MOUNT_HOST_CLI", False)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        agent,
        "_resolve_container_codex_binary_host_path",
        lambda: str(tmp_path / "linux_codex"),
    )
    monkeypatch.setattr(
        agent,
        "_resolve_container_rg_binary_host_path",
        lambda: str(tmp_path / "linux_rg"),
    )

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=True,
    )

    docker_command = result["stages"]["execution"]["docker_result"]["command"]
    joined = " ".join(docker_command)

    assert "--entrypoint" in docker_command
    assert "/usr/local/bin/codex" in docker_command
    assert ":/usr/local/bin/codex:ro" not in joined
    assert ":/usr/local/bin/rg:ro" not in joined


def test_codex_experiment_agent_live_dry_run_plan_rewrites_workspace_write_for_container(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "ai4s-codex-executor:latest")
    monkeypatch.setattr(ExperimentConfig, "CODEX_SANDBOX", "workspace-write")
    monkeypatch.setattr(ExperimentConfig, "CODEX_MOUNT_HOST_CLI", False)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=True,
    )

    execution_stage = result["stages"]["execution"]
    docker_command = execution_stage["docker_result"]["command"]
    current_stage_context = execution_stage["current_stage_context"]

    assert execution_stage["docker_result"]["execution_status"] == "dry_run"
    assert execution_stage["codex_sandbox"] == "danger-full-access"
    assert current_stage_context["requested_sandbox"] == "workspace-write"
    assert current_stage_context["resolved_sandbox"] == "danger-full-access"
    assert (
        current_stage_context["sandbox_resolution_reason"]
        == "live_docker_workspace_write_requires_outer_container_isolation"
    )
    assert "--dangerously-bypass-approvals-and-sandbox" in docker_command
    assert "--sandbox" not in docker_command


def test_codex_experiment_agent_dry_run_plan_uses_gpu_passthrough_when_gpu_mode_is_prefer(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "dry_run")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "ai4s-codex-executor:latest")
    monkeypatch.setattr(ExperimentConfig, "CODEX_MOUNT_HOST_CLI", False)
    monkeypatch.setattr(ExperimentConfig, "EXPERIMENT_GPU_MODE", "prefer")

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=True,
    )

    docker_command = result["stages"]["execution"]["docker_result"]["command"]
    current_stage_context = result["stages"]["execution"]["current_stage_context"]
    host_status = result["stages"]["execution"]["host_status"]

    assert "--gpus" in docker_command
    assert "all" in docker_command
    assert current_stage_context["gpu_mode"] == "prefer"
    assert host_status["gpu_mode"] == "prefer"


def test_codex_experiment_agent_dry_run_plan_uses_gpu_passthrough_when_gpu_mode_is_require(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "dry_run")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "ai4s-codex-executor:latest")
    monkeypatch.setattr(ExperimentConfig, "CODEX_MOUNT_HOST_CLI", False)
    monkeypatch.setattr(ExperimentConfig, "EXPERIMENT_GPU_MODE", "require")

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=True,
    )

    docker_command = result["stages"]["execution"]["docker_result"]["command"]

    assert "--gpus" in docker_command
    assert "all" in docker_command


def test_codex_experiment_agent_dry_run_plan_skips_gpu_passthrough_when_gpu_mode_is_off(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "dry_run")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "ai4s-codex-executor:latest")
    monkeypatch.setattr(ExperimentConfig, "CODEX_MOUNT_HOST_CLI", False)
    monkeypatch.setattr(ExperimentConfig, "EXPERIMENT_GPU_MODE", "off")

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=True,
    )

    docker_command = result["stages"]["execution"]["docker_result"]["command"]
    current_stage_context = result["stages"]["execution"]["current_stage_context"]
    host_status = result["stages"]["execution"]["host_status"]

    assert "--gpus" not in docker_command
    assert current_stage_context["gpu_mode"] == "off"
    assert host_status["gpu_mode"] == "off"


def test_codex_experiment_agent_dry_run_plan_supports_observable_container_mode(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "dry_run")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "my-project-base:v1")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_OBSERVABLE_MODE", True)
    monkeypatch.setattr(ExperimentConfig, "CODEX_MOUNT_HOST_CLI", True)
    monkeypatch.setattr(
        ExperimentConfig,
        "CODEX_DOCKER_CONTAINER_NAME_PREFIX",
        "codex-observe",
    )

    fake_codex = tmp_path / "linux_codex"
    fake_rg = tmp_path / "linux_rg"
    fake_codex.write_text("", encoding="utf-8")
    fake_rg.write_text("", encoding="utf-8")

    monkeypatch.setattr(
        "agents.codex_experiment_agent.Config.resolve_model_config",
        lambda *args, **kwargs: {
            "model": "gpt-5.4",
            "api_key": "demo-key",
            "base_url": "https://right.codes/codex/v1",
        },
    )

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        agent,
        "_resolve_container_codex_binary_host_path",
        lambda: str(fake_codex),
    )
    monkeypatch.setattr(
        agent,
        "_resolve_container_rg_binary_host_path",
        lambda: str(fake_rg),
    )

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=True,
    )

    docker_result = result["stages"]["execution"]["docker_result"]
    cli_plan = result["stages"]["execution"]["codex_cli_plan"]
    host_status = result["stages"]["execution"]["host_status"]

    assert docker_result["container_name"].startswith("codex-observe-executor-")
    assert "--rm" not in docker_result["command"]
    assert "--name" in docker_result["command"]
    assert cli_plan["observable_container_mode"] is True
    assert cli_plan["observable_container_name"] == docker_result["container_name"]
    assert host_status["observable_container_mode"] is True
    assert host_status["observable_container_name"] == docker_result["container_name"]


def test_codex_experiment_agent_follow_up_override_enables_observable_container_mode(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "dry_run")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "my-project-base:v1")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_OBSERVABLE_MODE", False)
    monkeypatch.setattr(ExperimentConfig, "CODEX_MOUNT_HOST_CLI", True)

    fake_codex = tmp_path / "linux_codex"
    fake_rg = tmp_path / "linux_rg"
    fake_codex.write_text("", encoding="utf-8")
    fake_rg.write_text("", encoding="utf-8")

    monkeypatch.setattr(
        "agents.codex_experiment_agent.Config.resolve_model_config",
        lambda *args, **kwargs: {
            "model": "gpt-5.4",
            "api_key": "demo-key",
            "base_url": "https://right.codes/codex/v1",
        },
    )

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        agent,
        "_resolve_container_codex_binary_host_path",
        lambda: str(fake_codex),
    )
    monkeypatch.setattr(
        agent,
        "_resolve_container_rg_binary_host_path",
        lambda: str(fake_rg),
    )

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=True,
        follow_up_context={"codex_docker_observable_mode_override": True},
    )

    docker_result = result["stages"]["execution"]["docker_result"]
    cli_plan = result["stages"]["execution"]["codex_cli_plan"]
    host_status = result["stages"]["execution"]["host_status"]

    assert docker_result["container_name"].startswith("codex-observe-executor-")
    assert "--rm" not in docker_result["command"]
    assert "--name" in docker_result["command"]
    assert cli_plan["observable_container_mode"] is True
    assert host_status["observable_container_mode"] is True
    assert host_status["observable_container_name"] == docker_result["container_name"]


def test_codex_experiment_agent_live_skeleton_validates_final_output(tmp_path, monkeypatch):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    fake_docker_runner = _FakeDockerRunner(tmp_path)
    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=fake_docker_runner,
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]
    assert result["experiment_backend"] == "codex"
    assert execution_stage["status"] == "completed"
    assert execution_stage["docker_result"]["execution_status"] == "completed"
    assert execution_stage["codex_cli_validation"]["schema_valid"] is True
    assert execution_stage["artifact_status"] == "schema_valid"
    assert Path(execution_stage["artifacts"]["parsed_output_json"]).exists()
    assert fake_docker_runner.last_inner_command[0] == "exec"
    assert execution_stage["codex_sandbox"] == "danger-full-access"
    assert execution_stage["current_stage_context"]["requested_sandbox"] == "workspace-write"
    assert execution_stage["current_stage_context"]["resolved_sandbox"] == "danger-full-access"
    assert (
        execution_stage["current_stage_context"]["sandbox_resolution_reason"]
        == "live_docker_workspace_write_requires_outer_container_isolation"
    )
    assert "--dangerously-bypass-approvals-and-sandbox" in fake_docker_runner.last_inner_command
    assert "--sandbox" not in fake_docker_runner.last_inner_command
    assert fake_docker_runner.last_stdin_text

    run_root = tmp_path / "experiment_results" / "codex_runs" / execution_stage["run_id"]
    shared_dir = run_root / "shared"
    stage_dir = run_root / "stages" / "stage1_basic_validation"
    executor_dir = stage_dir / "executor" / "attempt_01"
    reviewer_dir = stage_dir / "reviewer" / "review_01"

    prompt_text = (executor_dir / "prompt.txt").read_text(encoding="utf-8")
    reviewer_prompt_text = (reviewer_dir / "prompt.txt").read_text(encoding="utf-8")
    assert fake_docker_runner.last_stdin_text == reviewer_prompt_text
    assert "ai4s-experiment-executor" in prompt_text
    assert "ai4s-current-run" in prompt_text
    assert "hypothesis.md" in prompt_text
    assert "stage_context.json" in prompt_text
    assert "executor_brief.json" in prompt_text
    assert "stage_handoff.json" in prompt_text
    assert "follow_up_experiment_plan.json" in prompt_text
    assert "stage1_dataset_slice_plan.json" in prompt_text
    assert "dataset_access_policy.json" in prompt_text
    assert "Stage 1 hard execution limits:" in prompt_text
    assert "Read executor_brief.json first and obey its critical_constraints block" in prompt_text
    assert "HARD DATA SCOPE: use exactly these Stage 1 files: 1AKE.pdb, 1ank.pdb, 2AK2.pdb, 4AKE.pdb." in prompt_text
    assert "HARD EPOCH CAP: never exceed 40 training epochs in any single model path." in prompt_text
    assert "HARD VARIANT CAP: never exceed 2 model variants in Stage 1." in prompt_text
    assert "Reuse the preseeded validator script at /workspace/project/results/" in prompt_text
    assert "keep at least one provenance field directly on data_source: dataset_id, url, version, or citation." in prompt_text
    assert "prefer including both data_source.dataset_id and data_source.citation." in prompt_text
    assert "Do not run a full prototype experiment outside the final stage-owned entrypoint." in prompt_text
    assert "Write the final stage-owned entrypoint first, then execute that same entrypoint in place." in prompt_text
    assert "At most one full Stage 1 execution plus one repair rerun before final structured output packaging." in prompt_text
    assert "approved restricted model bootstrap path" in prompt_text
    assert "Shared public backbone cache root: /workspace/project/ai4s_datasets/pretrained_backbones." in prompt_text
    assert "only these public backbone ids are approved for the shared cache: facebook/esmfold_v1." in prompt_text
    assert "not for run-scoped checkpoints or stage-generated artifacts." in prompt_text
    assert "Do not stop at checkpoint-readiness probing alone" in prompt_text
    assert "Do not substitute a proxy, random-init, or artifact-only path" in prompt_text
    assert "Once the final stage-owned entrypoint and validator pass, return the final structured JSON immediately." in prompt_text
    assert "dataset_registry_snapshot.json" in prompt_text
    assert "Required canonical artifact keys:" in prompt_text
    assert "Canonical artifact paths:" not in prompt_text
    assert "Validator script path:" not in prompt_text
    assert Path(execution_stage["artifacts"]["output_schema_json"]).exists()
    assert Path(execution_stage["artifacts"]["stdout_txt"]).exists()
    assert Path(execution_stage["artifacts"]["events_jsonl"]).exists()
    assert Path(execution_stage["artifacts"]["stderr_txt"]).exists()
    assert (shared_dir / "artifact_probe_latest.json").exists()
    assert (shared_dir / "artifact_validation_summary.json").exists()
    assert (reviewer_dir / "input_package.json").exists()
    assert (reviewer_dir / "prompt.txt").exists()
    assert (reviewer_dir / "output_schema.json").exists()

    reviewer_input = json.loads(
        (reviewer_dir / "input_package.json").read_text(encoding="utf-8")
    )
    artifact_validation = json.loads(
        (shared_dir / "artifact_validation_summary.json").read_text(
            encoding="utf-8"
        )
    )

    assert reviewer_input["executor_summary"] == "Executed stage1."
    assert reviewer_input["commands_run_summary"] == ["python run.py"]
    assert "ai4s-implementation-reviewer" in reviewer_prompt_text
    assert "ai4s-current-review" in reviewer_prompt_text
    assert "reviewer_input_package.json" in reviewer_prompt_text
    assert "artifact_validation_summary.json" in reviewer_prompt_text
    assert artifact_validation["ready"] is False
    assert execution_stage["reviewer"]["status"] == "completed"
    assert execution_stage["reviewer"]["verdict"] == "pass"
    assert execution_stage["failure_taxonomy"]["has_failure"] is True
    assert (
        execution_stage["failure_taxonomy"]["failure_type"]
        == "artifact_validation_failure"
    )
    assert (
        execution_stage["failure_taxonomy"]["failure_stage"] == "artifact_contract"
    )
    assert (
        execution_stage["failure_taxonomy"]["host_next_action"]
        == "repair_stage_artifacts"
    )
    assert result["stage_snapshot"]["next_action"] == "obtain_runnable_experiment_signal"


def test_codex_experiment_agent_auto_installs_missing_dependency_and_reruns_in_session(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    fake_docker_runner = _MissingDependencyAutoRepairDockerRunner(tmp_path)
    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=fake_docker_runner,
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]
    dependency_auto_repair = execution_stage["dependency_auto_repair"]
    package_change = (
        "python -m pip install --disable-pip-version-check --no-input pydantic"
    )

    assert execution_stage["status"] == "completed"
    assert execution_stage["docker_result"]["execution_status"] == "completed"
    assert execution_stage["codex_cli_validation"]["schema_valid"] is True
    assert dependency_auto_repair["attempted"] is True
    assert dependency_auto_repair["completed"] is True
    assert dependency_auto_repair["package_changes"] == [package_change]
    assert dependency_auto_repair["events"][0]["module_name"] == "pydantic"
    assert fake_docker_runner.install_commands == [package_change.split(" ")]
    assert execution_stage["dependency_auto_repair_attempted"] is True
    assert execution_stage["dependency_auto_repair_completed"] is True
    assert execution_stage["host_status"]["dependency_auto_repair_attempted"] is True
    assert execution_stage["host_status"]["dependency_auto_repair_completed"] is True
    assert execution_stage["reviewer"]["status"] == "completed"

    run_manifest_path = Path(
        execution_stage["artifact_layout"]["canonical_host_paths"]["run_manifest_json"]
    )
    run_manifest_payload = json.loads(run_manifest_path.read_text(encoding="utf-8"))
    assert package_change in run_manifest_payload["package_changes"]


def test_codex_experiment_agent_gives_codex_runtime_repair_round_before_host_dependency_fallback(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    fake_docker_runner = _ExecutorSelfRepairDockerRunner(tmp_path)
    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=fake_docker_runner,
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]
    runtime_repair = execution_stage["executor_runtime_repair"]

    assert execution_stage["status"] == "completed"
    assert execution_stage["codex_cli_validation"]["schema_valid"] is True
    assert runtime_repair["attempted"] is True
    assert runtime_repair["completed"] is True
    assert len(runtime_repair["events"]) == 1
    assert execution_stage["dependency_auto_repair"]["attempted"] is False
    assert execution_stage["host_status"]["executor_runtime_repair_attempted"] is True
    assert execution_stage["host_status"]["executor_runtime_repair_completed"] is True
    assert fake_docker_runner.repair_prompts
    assert "continuing the same executor session after a failed runtime attempt" in (
        fake_docker_runner.repair_prompts[0].lower()
    )
    assert "ValueError: synthetic runtime failure" in fake_docker_runner.repair_prompts[0]


def test_codex_experiment_agent_classifies_runtime_failure_for_docker_timeout(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_RuntimeFailureDockerRunner(tmp_path),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    failure_taxonomy = result["stages"]["execution"]["failure_taxonomy"]
    host_status = result["stages"]["execution"]["host_status"]

    assert failure_taxonomy["has_failure"] is True
    assert failure_taxonomy["failure_type"] == "runtime_failure"
    assert failure_taxonomy["failure_stage"] == "execution_runtime"
    assert failure_taxonomy["failure_reason"] == "docker_timeout"
    assert failure_taxonomy["host_next_action"] == "inspect_codex_runtime_failure"
    assert host_status["failure_type"] == "runtime_failure"
    assert host_status["failure_reason"] == "docker_timeout"
    assert result["stage_snapshot"]["next_action"] == "inspect_codex_runtime_failure"


def test_codex_experiment_agent_runtime_failure_keeps_shadow_minimum_state_shape(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_RuntimeFailureDockerRunner(tmp_path),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    _assert_coordinator_shadow_minimum_state_shape(result)
    assert result["stages"]["execution"]["failure_taxonomy"]["status_bucket"] == "runtime_failure"
    assert result["stages"]["execution"]["artifact_validation"]["ready"] is False


def test_codex_experiment_agent_synthesizes_executor_output_after_timeout_when_artifacts_are_ready(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_ArtifactReadyTimeoutDockerRunner(tmp_path),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]
    failure_taxonomy = execution_stage["failure_taxonomy"]
    host_status = execution_stage["host_status"]

    assert execution_stage["docker_result"]["execution_status"] == "timeout"
    assert execution_stage["artifact_validation"]["ready"] is True
    assert execution_stage["codex_cli_validation"]["schema_valid"] is True
    assert execution_stage["codex_cli_validation"]["host_synthesized"] is True
    assert failure_taxonomy["has_failure"] is False
    assert failure_taxonomy["host_next_action"] == "launch_codex_reviewer"
    assert execution_stage["reviewer"]["status"] == "completed"
    assert execution_stage["reviewer"]["verdict"] == "pass"
    assert host_status["failure_type"] == ""
    assert host_status["runtime_status"] == "timeout"
    assert host_status["status"] == "completed"
    assert result["stage_snapshot"]["next_action"] == "complete_stage1_basic_validation"
    synthesized_output = json.loads(
        Path(execution_stage["artifacts"]["parsed_output_json"]).read_text(
            encoding="utf-8"
        )
    )
    assert synthesized_output["execution_status"] == "completed"
    assert "Host reconstructed executor output" in synthesized_output["summary"]


def test_codex_experiment_agent_synthesizes_reviewer_output_when_final_output_is_missing(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_ReviewerMissingOutputDockerRunner(tmp_path),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1 reviewer fallback",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]
    reviewer = execution_stage["reviewer"]
    implementation_review = execution_stage["implementation_review"]

    assert reviewer["status"] == "completed"
    assert reviewer["verdict"] == "pass"
    assert reviewer["cli_validation"]["schema_valid"] is True
    assert reviewer["cli_validation"]["host_synthesized"] is True
    assert Path(reviewer["artifacts"]["final_output_json"]).exists()
    assert Path(reviewer["artifacts"]["parsed_output_json"]).exists()
    assert implementation_review["gate_status"] == "passed"
    assert result["stage_snapshot"]["next_action"] == "complete_stage1_basic_validation"


def test_codex_experiment_agent_detects_when_ready_host_transition_truth_should_override_runtime_failure():
    assert CodexExperimentAgent._should_prefer_host_transition_truth_over_runtime_failure(
        failure_taxonomy={
            "failure_type": "runtime_failure",
            "runtime_status": "timeout",
        },
        artifact_validation={"ready": True},
        reviewer_verdict="pass",
        host_transition_gate={
            "gate_status": "ready",
            "stage_transition_candidate": True,
            "next_action": "complete_stage1_basic_validation",
        },
    ) is True


def test_build_failure_taxonomy_marks_artifact_ready_timeout_without_schema_output_as_execution_contract_failure():
    failure_taxonomy = CodexExperimentAgent._build_failure_taxonomy(
        skip_execution=False,
        dry_run=False,
        current_stage="stage1_basic_validation",
        docker_result={"execution_status": "timeout"},
        cli_validation={
            "schema_valid": False,
            "validation_error": "final_output_missing",
            "execution_status": "failed",
        },
        artifact_probe={"ready": True, "missing": [], "invalid": []},
        artifact_validation={
            "ready": True,
            "missing": [],
            "invalid": [],
            "schema_errors": [],
            "metrics_nonempty": True,
        },
    )

    assert failure_taxonomy["has_failure"] is True
    assert failure_taxonomy["failure_type"] == "execution_contract_failure"
    assert (
        failure_taxonomy["failure_reason"]
        == "cli_final_output_missing_after_artifact_ready_timeout"
    )
    assert failure_taxonomy["host_next_action"] == "repair_codex_execution_contract"


def test_reviewer_output_payload_semantically_valid_requires_reasons_and_changes_for_revise():
    assert (
        CodexExperimentAgent._reviewer_output_payload_semantically_valid(
            {
                "verdict": "pass",
                "summary": "ok",
                "reasons": [],
                "required_changes": [],
            }
        )
        is True
    )
    assert (
        CodexExperimentAgent._reviewer_output_payload_semantically_valid(
            {
                "verdict": "revise",
                "summary": "needs change",
                "reasons": ["missing evidence"],
                "required_changes": ["add evidence"],
            }
        )
        is True
    )
    assert (
        CodexExperimentAgent._reviewer_output_payload_semantically_valid(
            {
                "verdict": "revise",
                "summary": "needs change",
                "reasons": [],
                "required_changes": ["add evidence"],
            }
        )
        is False
    )
    assert (
        CodexExperimentAgent._reviewer_output_payload_semantically_valid(
            {
                "verdict": "revise",
                "summary": "needs change",
                "reasons": ["missing evidence"],
                "required_changes": [],
            }
        )
        is False
    )


def test_codex_experiment_agent_applies_ready_host_transition_override_to_terminal_status(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_RuntimeFailureDockerRunner(tmp_path),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        agent,
        "_should_prefer_host_transition_truth_over_runtime_failure",
        lambda **kwargs: True,
    )
    monkeypatch.setattr(
        agent,
        "_build_reconciled_transition_ready_failure_taxonomy",
        lambda **kwargs: {
            "schema_version": "codex_failure_taxonomy_v1",
            "provider": "codex",
            "current_stage": "stage1_basic_validation",
            "status_bucket": "ready",
            "has_failure": False,
            "failure_type": "",
            "failure_stage": "",
            "failure_reason": "",
            "host_next_action": "complete_stage1_basic_validation",
            "summary": "reconciled",
            "blocking_issues": [],
            "missing_artifacts": [],
            "invalid_artifacts": [],
            "runtime_status": "timeout",
            "cli_execution_status": "completed",
            "artifact_probe_ready": True,
            "artifact_validation_ready": True,
        },
    )

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]
    host_status = execution_stage["host_status"]

    assert execution_stage["status"] == "completed"
    assert execution_stage["docker_result"]["execution_status"] == "timeout"
    assert execution_stage["failure_taxonomy"]["has_failure"] is False
    assert execution_stage["failure_taxonomy"]["status_bucket"] == "ready"
    assert host_status["status"] == "completed"
    assert host_status["runtime_status"] == "timeout"
    assert host_status["failure_type"] == ""


def test_codex_experiment_agent_live_success_tolerates_nonfatal_codex_session_stderr(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    fake_docker_runner = _BenignSessionWarningStageArtifactDockerRunner(
        tmp_path,
        executor_artifact_mode="canonical",
    )
    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=fake_docker_runner,
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]
    host_status = execution_stage["host_status"]
    reviewer_stage = execution_stage["reviewer"]
    expected_fragment = "failed to record rollout items: thread"

    assert execution_stage["status"] == "completed"
    assert execution_stage["docker_result"]["execution_status"] == "completed"
    assert execution_stage["codex_cli_validation"]["schema_valid"] is True
    assert execution_stage["failure_taxonomy"]["has_failure"] is False
    assert host_status["status"] == "completed"
    assert host_status["runtime_status"] == "completed"
    assert host_status["runtime_warning_count"] == 1
    assert host_status["failure_type"] == ""
    assert reviewer_stage["status"] == "completed"
    assert reviewer_stage["verdict"] == "pass"
    assert result["stage_snapshot"]["next_action"] == "complete_stage1_basic_validation"

    executor_stderr = Path(execution_stage["artifacts"]["stderr_txt"]).read_text(
        encoding="utf-8"
    )
    reviewer_stderr = Path(reviewer_stage["artifacts"]["stderr_txt"]).read_text(
        encoding="utf-8"
    )
    executor_warning_path = Path(
        execution_stage["docker_result"]["stderr_warnings_path"]
    )
    reviewer_warning_path = Path(
        reviewer_stage["docker_result"]["stderr_warnings_path"]
    )
    assert execution_stage["docker_result"]["stderr_warning_count"] == 1
    assert reviewer_stage["docker_result"]["stderr_warning_count"] == 1
    assert executor_stderr == ""
    assert reviewer_stderr == ""
    assert executor_warning_path.exists()
    assert reviewer_warning_path.exists()
    assert expected_fragment in executor_warning_path.read_text(encoding="utf-8")
    assert expected_fragment in reviewer_warning_path.read_text(encoding="utf-8")


def test_codex_experiment_agent_classifies_execution_contract_failure_for_schema_invalid_output(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_SchemaInvalidDockerRunner(tmp_path),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    failure_taxonomy = result["stages"]["execution"]["failure_taxonomy"]
    host_status = result["stages"]["execution"]["host_status"]

    assert failure_taxonomy["has_failure"] is True
    assert failure_taxonomy["failure_type"] == "execution_contract_failure"
    assert failure_taxonomy["failure_stage"] == "execution_contract"
    assert failure_taxonomy["failure_reason"] == "cli_schema_invalid"
    assert failure_taxonomy["host_next_action"] == "repair_codex_execution_contract"
    assert host_status["failure_type"] == "execution_contract_failure"
    assert host_status["failure_reason"] == "cli_schema_invalid"
    assert (
        result["stage_snapshot"]["next_action"]
        == "repair_codex_execution_contract"
    )


def test_codex_experiment_agent_schema_invalid_failure_keeps_shadow_minimum_state_shape(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_SchemaInvalidDockerRunner(tmp_path),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    _assert_coordinator_shadow_minimum_state_shape(result)
    assert (
        result["stages"]["execution"]["failure_taxonomy"]["status_bucket"]
        == "execution_contract_failure"
    )
    assert result["stages"]["execution"]["artifact_validation"]["ready"] is False


def test_codex_experiment_agent_persists_stage_artifact_layout_and_validation_paths(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    fake_docker_runner = _StageArtifactFakeDockerRunner(
        tmp_path,
        executor_artifact_mode="canonical",
    )
    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=fake_docker_runner,
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]
    artifact_scope_id = execution_stage["artifact_scope_id"]
    artifact_layout = execution_stage["artifact_layout"]
    validation_summary = execution_stage["artifact_validation"]
    runtime_fingerprint = execution_stage["current_stage_context"]["runtime_fingerprint"]
    reviewer_stage = execution_stage["reviewer"]
    persisted_validation = json.loads(
        Path(execution_stage["artifacts"]["artifact_validation_summary_json"]).read_text(
            encoding="utf-8"
        )
    )

    assert artifact_layout["stage_name"] == "stage1_basic_validation"
    assert artifact_layout["canonical_container_paths"]["metrics_json"].endswith(
        f"/results/{artifact_scope_id}/metrics.json"
    )
    assert artifact_layout["stage_local_container_paths"]["metrics_json"].endswith(
        f"/results/{artifact_scope_id}/stage1/metrics.json"
    )
    assert artifact_layout["stage_generated_dir_container_path"].endswith(
        f"/results/{artifact_scope_id}/stage1/generated"
    )
    assert artifact_layout["validator_script_container_path"].endswith(
        f"/results/{artifact_scope_id}/stage1/validate_stage1_artifacts.py"
    )
    assert artifact_layout["validation_report_container_path"].endswith(
        f"/results/{artifact_scope_id}/stage1/stage1_validation_report.json"
    )
    assert Path(artifact_layout["validator_script_host_path"]).exists()
    assert Path(artifact_layout["validation_report_host_path"]).exists()
    assert Path(execution_stage["artifacts"]["validation_design_review_json"]).exists()
    assert Path(execution_stage["artifacts"]["runtime_fingerprint_json"]).exists()
    assert validation_summary["ready"] is True
    assert execution_stage["failure_taxonomy"]["has_failure"] is False
    assert (
        execution_stage["failure_taxonomy"]["host_next_action"]
        == "launch_codex_reviewer"
    )
    assert validation_summary["stage_local_artifact_paths"]["report_md"].endswith(
        f"/results/{artifact_scope_id}/stage1/report.md"
    )
    assert persisted_validation["canonical_artifact_paths"]["run_manifest_json"].endswith(
        f"/results/{artifact_scope_id}/run_manifest.json"
    )
    assert persisted_validation["validation_report_path"].endswith(
        f"/results/{artifact_scope_id}/stage1/stage1_validation_report.json"
    )
    assert result["stage_snapshot"]["next_action"] == "complete_stage1_basic_validation"
    assert reviewer_stage["status"] == "completed"
    assert reviewer_stage["verdict"] == "pass"
    assert reviewer_stage["cli_validation"]["schema_valid"] is True
    assert reviewer_stage["docker_result"]["execution_status"] == "completed"
    assert Path(reviewer_stage["artifacts"]["parsed_output_json"]).exists()
    assert execution_stage["host_status"]["reviewer_status"] == "completed"
    assert execution_stage["host_status"]["reviewer_verdict"] == "pass"
    assert execution_stage["host_status"]["host_next_action"] == "complete_stage1_basic_validation"
    assert execution_stage["implementation_review"]["gate_status"] == "passed"
    assert execution_stage["implementation_review"]["findings_verdict"] == "pass"
    assert runtime_fingerprint["schema_version"] == "stage_runtime_fingerprint_v1"
    assert runtime_fingerprint["verification_status"] == "verified"
    assert runtime_fingerprint["host_observed"]["entrypoint"].endswith(
        f"/results/{artifact_scope_id}/stage1/generated/basic_validation.py"
    )
    assert execution_stage["implementation_review"]["review_facets"][
        "runtime_conformance_verdict"
    ]["status"] == "passed"
    assert execution_stage["implementation_review"]["review_facets"][
        "method_contract_verdict"
    ]["status"] == "passed"
    assert execution_stage["experiment_state"]["implementation_review"]["gate_status"] == "passed"
    assert "artifact_validation_" + "feedback" not in execution_stage["experiment_state"]
    assert execution_stage["experiment_state"]["host_transition_gate"][
        "gate_status"
    ] == "ready"
    assert execution_stage["experiment_state"]["stage_phase_sequence"] == {
        "tracked_stage": "stage1_basic_validation",
        "required_sequence": [
            "implementation_review",
            "stage_transition",
        ],
        "recorded_sequence": [
            "implementation_review",
        ],
        "missing_required_phase_records": ["stage_transition"],
        "sequence_ready": False,
        "sequence_completed": False,
        "current_phase": "implementation_review",
        "current_phase_stage": "stage1_basic_validation",
        "current_phase_matches_tracked_stage": True,
        "next_expected_phase": "stage_transition",
        "invalid_transition_count": 0,
        "invalid_transitions": [],
    }
    assert execution_stage["experiment_state"]["stage_transition_candidate"] is True
    assert result["stage_snapshot"]["stage_transition_candidate"] is True
    assert result["stage_snapshot"]["current_stage"] == "stage1_basic_validation"
    assert execution_stage["experiment_stage_state"]["next_action"] == "complete_stage1_basic_validation"
    assert result["stage_snapshot"]["next_action"] == "complete_stage1_basic_validation"


def test_codex_experiment_agent_persists_claimability_aware_evidence_rows_summary(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_StageArtifactEvidenceRowsFakeDockerRunner(
            tmp_path,
            executor_artifact_mode="canonical",
        ),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]
    evidence_rows = execution_stage["artifact_validation"]["details"]["evidence_rows_json"]
    persisted_validation = json.loads(
        Path(execution_stage["artifacts"]["artifact_validation_summary_json"]).read_text(
            encoding="utf-8"
        )
    )
    persisted_rows = persisted_validation["details"]["evidence_rows_json"]["evidence_rows"]

    assert evidence_rows["present"] is True
    assert evidence_rows["ready"] is True
    assert evidence_rows["promotion_ready"] is True
    assert persisted_rows[0]["host_claimability_tier"] == "diagnostic_only"
    assert persisted_rows[0]["recommended_usage"] == "diagnostic_only"
    assert persisted_rows[0]["promotion_status"] == "validated_diagnostic"
    assert persisted_rows[1]["host_claimability_tier"] == "diagnostic_only"
    assert persisted_rows[1]["recommended_usage"] == "diagnostic_only"
    assert persisted_rows[1]["promotion_status"] == "validated_diagnostic"
    assert persisted_rows[1]["retain_for_diagnostics"] is True


def test_codex_experiment_agent_reviewer_blocked_result_drives_host_gate_semantics(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_ReviewerReviseDockerRunner(
            tmp_path,
            executor_artifact_mode="canonical",
        ),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]

    assert execution_stage["reviewer"]["status"] == "completed"
    assert execution_stage["reviewer"]["verdict"] == "revise"
    assert execution_stage["implementation_review"]["gate_status"] == "blocked"
    assert execution_stage["implementation_review"]["findings_verdict"] == "revise"
    assert execution_stage["host_status"]["host_next_action"] == "revise_hypothesis_faithful_implementation"
    assert result["stage_snapshot"]["next_action"] == "revise_hypothesis_faithful_implementation"
    assert execution_stage["experiment_stage_state"]["next_action"] == "revise_hypothesis_faithful_implementation"
    assert execution_stage["experiment_state"]["implementation_review"]["gate_status"] == "blocked"
    assert "artifact_validation_" + "feedback" not in execution_stage["experiment_state"]
    assert execution_stage["experiment_state"]["stage_phase_sequence"] == {
        "tracked_stage": "stage1_basic_validation",
        "required_sequence": [
            "implementation_review",
            "stage_transition",
        ],
        "recorded_sequence": ["implementation_review"],
        "missing_required_phase_records": [
            "stage_transition",
        ],
        "sequence_ready": False,
        "sequence_completed": False,
        "current_phase": "implementation_review",
        "current_phase_stage": "stage1_basic_validation",
        "current_phase_matches_tracked_stage": True,
        "next_expected_phase": "stage_transition",
        "invalid_transition_count": 0,
        "invalid_transitions": [],
    }
    assert execution_stage["experiment_state"]["stage_transition_candidate"] is False
    assert result["stage_snapshot"]["stage_transition_candidate"] is False


def test_codex_stage1_end_to_end_host_transition_and_resume_plan_chain(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_StageArtifactFakeDockerRunner(
            tmp_path,
            executor_artifact_mode="canonical",
        ),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]
    assert execution_stage["status"] == "completed"
    assert execution_stage["artifact_validation"]["ready"] is True
    assert execution_stage["reviewer"]["status"] == "completed"
    assert execution_stage["reviewer"]["verdict"] == "pass"
    assert execution_stage["implementation_review"]["gate_status"] == "passed"
    assert "artifact_validation_" + "feedback" not in execution_stage["experiment_state"]
    assert execution_stage["experiment_state"]["host_transition_gate"][
        "gate_status"
    ] == "ready"
    assert execution_stage["experiment_state"]["stage_transition_candidate"] is True
    assert result["stage_snapshot"]["next_action"] == "complete_stage1_basic_validation"

    workflow = object.__new__(DiscoveryWorkflow)
    workflow._assess_paper_readiness = lambda **kwargs: {
        "ready": False,
        "blocking_issues": ["stage2_real_dataset_validation_not_completed"],
    }
    result["stages"]["analysis"] = {
        "objective_assessment": {
            "status": "unmet",
            "reason": "stage1_contract_not_fully_closed",
            "blocking_issues": ["real_dataset_stage_not_reached"],
        }
    }
    objective_summary = workflow._summarize_final_objective_status(result)

    coordinator = object.__new__(ExperimentCoordinator)
    publication_view = coordinator.build_discovery_publication_view(
        experiment_results=result,
        final_objective_summary=objective_summary,
    )
    follow_up_plan = coordinator.build_follow_up_experiment_plan(
        publication_view=publication_view,
        experiment_id=result["experiment_id"],
    )
    objective_summary["follow_up_experiment_plan"] = follow_up_plan
    checkpoint_payload = ExperimentCoordinator.build_experiment_checkpoint_payload(
        user_goal="Validate stage1",
        goal="Validate stage1",
        hypothesis="Test hypothesis",
        experiment_id=result["experiment_id"],
        domain="protein_structure",
        experiment_results=result,
        final_objective_summary=objective_summary,
    )
    resume_policy = coordinator.resolve_follow_up_resume_policy(
        checkpoint_data={
            "experiment_id": result["experiment_id"],
            "data": checkpoint_payload,
        },
        explicit_start_stage="experiment",
    )

    expected_plan = {
        "plan_type": "resume_stage_contract_retry",
        "resume_from": result["experiment_id"],
        "follow_up_intent": "resume_stage_contract_retry",
        "start_stage": "stage1_basic_validation",
        "sandbox_mode": "new",
        "recommended_next_action": "complete_stage1_basic_validation",
        "state_aware_route": "stage_contract_incomplete",
        "reason": "complete_stage1_basic_validation",
        "reuse_existing_experiment_context": True,
    }

    assert objective_summary["recommended_next_action"] == "complete_stage1_basic_validation"
    assert publication_view["recommended_next_action"] == "complete_stage1_basic_validation"
    assert follow_up_plan == expected_plan
    assert checkpoint_payload["follow_up_experiment_plan"] == expected_plan
    assert (
        checkpoint_payload["experiment_entry_snapshot"]["follow_up_experiment_plan"]
        == expected_plan
    )
    assert resume_policy["effective_start_stage"] == "stage1_basic_validation"
    assert resume_policy["follow_up_experiment_plan"] == expected_plan
    assert resume_policy["resume_reason"] == "complete_stage1_basic_validation"


def test_codex_stage1_host_transition_phase_advances_to_stage2_when_host_approves_exit(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_StageArtifactFakeDockerRunner(
            tmp_path,
            executor_artifact_mode="canonical",
        ),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]
    assert execution_stage["experiment_state"]["stage_transition_candidate"] is True

    supervision_state = deepcopy(execution_stage["supervision_state"])
    SupervisionEngine.transition_phase(
        supervision_state,
        phase="stage_transition",
        round_idx=2,
        reason="host_transition_approved",
        stage_name="stage1_basic_validation",
    )
    transitioned_stage_state = ExperimentStateMachine.apply_supervision_decision(
        deepcopy(result["stage_snapshot"]),
        {
            "allow_stage_exit": True,
            "allow_paper_entry": False,
            "next_stage": "stage2_real_dataset_validation",
            "next_action": "continue_stage2_real_dataset_validation",
        },
    )

    assert SupervisionEngine.stage_phase_recorded(
        supervision_state,
        stage_name="stage1_basic_validation",
        phase_name="stage_transition",
    ) is True
    assert SupervisionEngine.get_missing_required_stage_phase_records(
        supervision_state,
        stage_name="stage1_basic_validation",
    ) == []
    assert transitioned_stage_state["current_stage"] == "stage2_real_dataset_validation"
    assert transitioned_stage_state["candidate_next_stage"] == "stage3_systematic_tuning"
    assert transitioned_stage_state["next_action"] == "continue_stage2_real_dataset_validation"
    assert transitioned_stage_state["stage_transition_candidate"] is False
    assert transitioned_stage_state["current_stage_exit_ready"] is False
    assert "stage1_basic_validation" in transitioned_stage_state["completed_stages"]


def test_codex_stage_loop_real_pipeline_carries_prior_completed_stages_and_reuses_run_tree(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_MultiStageLoopDockerRunner(
            tmp_path,
            executor_artifact_mode="canonical",
        ),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_stage_loop(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate all stages",
        skip_execution=False,
        start_stage="stage1_basic_validation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    stage_order = [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ]
    execution_stage = result["stages"]["execution"]
    run_id = execution_stage["run_id"]
    run_summary = json.loads(
        (
            tmp_path
            / "experiment_results"
            / "codex_runs"
            / run_id
            / "run_summary.json"
        ).read_text(encoding="utf-8")
    )
    stage1_record = json.loads(
        (
            tmp_path
            / "experiment_results"
            / "codex_runs"
            / run_id
            / "stages"
            / "stage1_basic_validation"
            / "stage_record.json"
        ).read_text(encoding="utf-8")
    )
    stage1_transition_snapshot = json.loads(
        (
            tmp_path
            / "experiment_results"
            / "codex_runs"
            / run_id
            / "stages"
            / "stage1_basic_validation"
            / "transition_gate_snapshot.json"
        ).read_text(encoding="utf-8")
    )

    assert [item["current_stage"] for item in result["stage_loop"]["history"]] == stage_order
    assert result["stage_loop"]["terminal_stage_ready"] is True
    assert result["stage_loop"]["stop_reason"] == (
        "terminal_stage_ready_for_completed_packaging"
    )
    assert execution_stage["executor_session_index"] == 5
    assert execution_stage["executor_attempt_index"] == 1
    assert execution_stage["reviewer_round_index"] == 1
    assert len({item["experiment_id"] for item in result["stage_loop"]["history"]}) == 1
    assert len({item["artifact_scope_id"] for item in result["stage_loop"]["history"]}) == 1
    assert result["stage_snapshot"]["current_stage"] == "stage5_component_ablation"
    assert result["stage_snapshot"]["candidate_next_stage"] == "completed"
    assert result["stage_snapshot"]["next_action"] == "return_structured_experiment_result"
    assert result["stage_snapshot"]["completed_stages"] == stage_order
    assert result["experiment_state"]["completed_stages"] == stage_order
    assert result["experiment_state"]["stage_phase_sequence"]["recorded_sequence"] == [
        "implementation_review",
        "stage_transition",
    ]
    assert result["experiment_state"]["stage_phase_sequence"][
        "missing_required_phase_records"
    ] == []
    assert run_summary["stage_loop"]["terminal_stage_ready"] is True
    assert run_summary["stage_snapshot"]["completed_stages"] == stage_order
    assert "current_stage_context" not in run_summary["stages"]["execution"]
    assert "resume_policy" not in run_summary["stages"]["execution"]
    assert "stage_record" not in run_summary["stages"]["execution"]
    assert stage1_record["carryover_manifest"]["stage_transition_committed"] is True
    assert stage1_record["carryover_manifest"]["next_stage"] == "stage2_real_dataset_validation"
    assert stage1_transition_snapshot["stage_name"] == "stage1_basic_validation"
    assert (
        stage1_transition_snapshot["host_transition_gate"]["current_stage"]
        == "stage1_basic_validation"
    )
    assert (
        stage1_transition_snapshot["host_transition_gate"]["candidate_next_stage"]
        == "stage2_real_dataset_validation"
    )
    assert result["final_closure"]["schema_version"] == "paper_ready_final_closure_v1"
    assert (
        result["final_closure"]["paper_facing_final_hypothesis"]["source"]
        == "host_terminal_packaging"
    )
    assert (
        result["final_closure"]["final_result_summary"]["host_next_action"]
        == "return_structured_experiment_result"
    )
    assert (
        result["final_closure"]["stage4_exploration_summary"]["novelty_note"]["summary"]
        != ""
    )
    assert (
        result["final_closure"]["ablation_summary"]["controlled_fairness_check"][
            "same_dataset"
        ]
        is True
    )
    assert Path(
        result["final_closure"]["artifact_path_index"]["host_run"]["final_closure_json"]
    ).exists()
    assert run_summary["final_closure"]["schema_version"] == "paper_ready_final_closure_v1"


def test_codex_stage_loop_prints_stage_entry_for_each_iteration(
    tmp_path,
    monkeypatch,
    capsys,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_MultiStageLoopDockerRunner(
            tmp_path,
            executor_artifact_mode="canonical",
        ),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    agent.run_stage_loop(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate all stages",
        skip_execution=False,
        start_stage="stage1_basic_validation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    captured = capsys.readouterr()
    assert "[STAGE] Entering stage: stage1_basic_validation [stage_loop iteration=1]" in captured.out
    assert "[STAGE] Entering stage: stage2_real_dataset_validation [stage_loop iteration=2]" in captured.out
    assert "[STAGE] Entering stage: stage3_systematic_tuning [stage_loop iteration=3]" in captured.out


def test_checkpoint_resumed_codex_stage_loop_runs_stage1_through_stage5(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    bootstrap_agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_StageArtifactFakeDockerRunner(
            tmp_path,
            executor_artifact_mode="canonical",
        ),
    )
    bootstrap_agent.project_root = tmp_path
    bootstrap_agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    bootstrap_agent.results_dir.mkdir(parents=True, exist_ok=True)

    initial_result = bootstrap_agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate all stages",
        skip_execution=False,
        start_stage="stage1_basic_validation",
    )

    workflow = object.__new__(DiscoveryWorkflow)
    workflow._assess_paper_readiness = lambda **kwargs: {
        "ready": False,
        "blocking_issues": ["stage2_real_dataset_validation_not_completed"],
    }
    initial_result["stages"]["analysis"] = {
        "objective_assessment": {
            "status": "unmet",
            "reason": "stage1_contract_not_fully_closed",
            "blocking_issues": ["real_dataset_stage_not_reached"],
        }
    }
    objective_summary = workflow._summarize_final_objective_status(initial_result)

    resume_agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_MultiStageLoopDockerRunner(
            tmp_path,
            executor_artifact_mode="canonical",
        ),
    )
    resume_agent.project_root = tmp_path
    resume_agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    resume_agent.results_dir.mkdir(parents=True, exist_ok=True)
    coordinator = ExperimentCoordinator(experiment_agent=resume_agent)

    publication_view = coordinator.build_discovery_publication_view(
        experiment_results=initial_result,
        final_objective_summary=objective_summary,
    )
    follow_up_plan = coordinator.build_follow_up_experiment_plan(
        publication_view=publication_view,
        experiment_id=initial_result["experiment_id"],
    )
    objective_summary["follow_up_experiment_plan"] = follow_up_plan
    checkpoint_payload = ExperimentCoordinator.build_experiment_checkpoint_payload(
        user_goal="Validate all stages",
        goal="Validate all stages",
        hypothesis="Test hypothesis",
        experiment_id=initial_result["experiment_id"],
        domain="protein_structure",
        experiment_results=initial_result,
        final_objective_summary=objective_summary,
    )

    checkpoint_store = ExperimentCheckpoint(
        checkpoint_dir=str(tmp_path / "experiment_checkpoints")
    )
    checkpoint_path = checkpoint_store.save_checkpoint(
        initial_result["experiment_id"],
        "experiment",
        checkpoint_payload,
    )
    loaded_checkpoint = checkpoint_store.load_checkpoint(initial_result["experiment_id"])

    assert Path(checkpoint_path).exists()
    assert loaded_checkpoint is not None

    resume_policy = coordinator.resolve_follow_up_resume_policy(
        checkpoint_data=loaded_checkpoint,
        explicit_start_stage="experiment",
    )
    resumed_result = coordinator.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate all stages",
        skip_execution=False,
        resume_from=initial_result["experiment_id"],
        start_stage=resume_policy["effective_start_stage"],
        sandbox_mode=resume_policy["preferred_mode"] or "new",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
        benchmark_evidence_bundle=resume_policy["benchmark_evidence_bundle"],
    )

    stage_order = [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ]
    execution_stage = resumed_result["stages"]["execution"]
    run_summary = json.loads(
        (
            tmp_path
            / "experiment_results"
            / "codex_runs"
            / execution_stage["run_id"]
            / "run_summary.json"
        ).read_text(encoding="utf-8")
    )

    assert resume_policy["effective_start_stage"] == "stage1_basic_validation"
    assert (
        resume_policy["follow_up_experiment_plan"]["recommended_next_action"]
        == "complete_stage1_basic_validation"
    )
    assert execution_stage["run_id"] == initial_result["stages"]["execution"]["run_id"]
    assert execution_stage["resume_policy"]["resume_requested"] is True
    assert execution_stage["resume_policy"]["existing_run_state_detected"] is True
    assert execution_stage["executor_session_index"] == 6
    assert execution_stage["executor_attempt_index"] == 1
    assert execution_stage["reviewer_round_index"] == 1
    assert [item["current_stage"] for item in resumed_result["stage_loop"]["history"]] == (
        stage_order
    )
    assert resumed_result["stage_loop"]["terminal_stage_ready"] is True
    assert resumed_result["stage_loop"]["stop_reason"] == (
        "terminal_stage_ready_for_completed_packaging"
    )
    assert resumed_result["stage_snapshot"]["current_stage"] == "stage5_component_ablation"
    assert resumed_result["stage_snapshot"]["candidate_next_stage"] == "completed"
    assert resumed_result["stage_snapshot"]["next_action"] == (
        "return_structured_experiment_result"
    )
    assert resumed_result["stage_snapshot"]["completed_stages"] == stage_order
    assert run_summary["stage_loop"] == resumed_result["stage_loop"]


def test_codex_stage_loop_real_pipeline_injects_consistent_host_transition_history_across_result_surfaces(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_MultiStageLoopDockerRunner(
            tmp_path,
            executor_artifact_mode="canonical",
        ),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_stage_loop(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate all stages",
        skip_execution=False,
        start_stage="stage1_basic_validation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    stage_order = [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ]
    expected_next_stages = [
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
        "completed",
    ]
    expected_host_actions = [
        "complete_stage1_basic_validation",
        "complete_stage2_real_dataset_validation",
        "complete_stage3_systematic_tuning",
        "complete_stage4_research_exploration",
        "complete_stage5_component_ablation",
    ]
    execution_stage = result["stages"]["execution"]
    canonical_resume_context = result[EXPERIMENT_EXECUTION_PACKAGE_KEY]["resume_context"]
    execution_resume_context = execution_stage["current_stage_context"]["resume_context"]
    run_id = execution_stage["run_id"]
    run_summary = json.loads(
        (
            tmp_path
            / "experiment_results"
            / "codex_runs"
            / run_id
            / "run_summary.json"
        ).read_text(encoding="utf-8")
    )

    history = result["stage_loop"]["history"]
    assert [item["current_stage"] for item in history] == stage_order
    assert [item["next_stage"] for item in history] == expected_next_stages
    assert [item["host_next_action"] for item in history] == expected_host_actions
    assert [item["transition_candidate"] for item in history] == [True] * len(stage_order)
    assert result["stage_loop"]["visited_stages"] == stage_order
    assert result["stage_loop"]["terminal_stage_ready"] is True
    assert result["stage_loop"]["stop_reason"] == (
        "terminal_stage_ready_for_completed_packaging"
    )

    assert result["resume_context"]["stage_loop"] == result["stage_loop"]
    assert result["resume_context"]["follow_up_context"]["stage_loop"] == result["stage_loop"]
    assert canonical_resume_context["stage_loop"] == result["stage_loop"]
    assert canonical_resume_context["follow_up_context"]["stage_loop"] == result["stage_loop"]
    assert execution_resume_context["stage_loop"] == result["stage_loop"]
    assert execution_resume_context["follow_up_context"]["stage_loop"] == result["stage_loop"]
    assert run_summary["stage_loop"] == result["stage_loop"]

    assert execution_stage["host_transition_gate"]["current_stage"] == "stage5_component_ablation"
    assert execution_stage["host_transition_gate"]["candidate_next_stage"] == "completed"
    assert execution_stage["host_transition_gate"]["next_action"] == (
        "return_structured_experiment_result"
    )
    assert execution_stage["host_transition_gate"]["stage_transition_candidate"] is False
    assert execution_stage["host_transition_gate"]["route_reason"] == (
        "completed_packaging_ready"
    )
    assert execution_stage["experiment_state"]["stage_phase_sequence"]["recorded_sequence"] == [
        "implementation_review",
        "stage_transition",
    ]
    assert execution_stage["experiment_state"]["stage_phase_sequence"][
        "missing_required_phase_records"
    ] == []


def test_codex_stage_loop_real_pipeline_retries_same_stage_after_reviewer_revision_before_advancing(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_ReviewerRetryingMultiStageLoopDockerRunner(tmp_path),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_stage_loop(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate all stages with reviewer-driven rerun",
        skip_execution=False,
        start_stage="stage1_basic_validation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    stage_history = result["stage_loop"]["history"]
    execution_stage = result["stages"]["execution"]
    run_root = (
        tmp_path
        / "experiment_results"
        / "codex_runs"
        / execution_stage["run_id"]
    )
    run_summary = json.loads((run_root / "run_summary.json").read_text(encoding="utf-8"))
    stage2_first_attempt = json.loads(
        (
            run_root
            / "stages"
            / "stage2_real_dataset_validation"
            / "executor"
            / "attempt_01"
            / "output"
            / "parsed_output.json"
        ).read_text(encoding="utf-8")
    )
    stage2_second_attempt = json.loads(
        (
            run_root
            / "stages"
            / "stage2_real_dataset_validation"
            / "executor"
            / "attempt_02"
            / "output"
            / "parsed_output.json"
        ).read_text(encoding="utf-8")
    )

    assert [item["current_stage"] for item in stage_history] == [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ]
    assert stage_history[1]["transition_candidate"] is False
    assert stage_history[1]["host_next_action"] == "revise_hypothesis_faithful_implementation"
    assert stage_history[2]["transition_candidate"] is True
    assert stage_history[2]["host_next_action"] == "complete_stage2_real_dataset_validation"
    assert stage2_first_attempt["summary"] == (
        "Executed stage2_real_dataset_validation attempt 1."
    )
    assert stage2_second_attempt["summary"] == (
        "Executed stage2_real_dataset_validation attempt 2."
    )
    assert execution_stage["executor_session_index"] == 5
    assert execution_stage["executor_attempt_index"] == 1
    assert execution_stage["reviewer_round_index"] == 1
    assert result["stage_loop"]["terminal_stage_ready"] is True
    assert result["stage_loop"]["stop_reason"] == (
        "terminal_stage_ready_for_completed_packaging"
    )
    assert result["stage_snapshot"]["current_stage"] == "stage5_component_ablation"
    assert result["stage_snapshot"]["next_action"] == "return_structured_experiment_result"
    assert result["stage_snapshot"]["completed_stages"] == [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ]
    assert run_summary["stage_loop"] == result["stage_loop"]


def test_codex_stage_loop_waits_for_stage5_transition_candidate_before_terminal_packaging(
    tmp_path,
):
    agent = object.__new__(CodexExperimentAgent)
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    calls: list[str] = []

    def _fake_run_full_pipeline(**kwargs):
        current_stage = kwargs.get("start_stage") or "stage5_component_ablation"
        calls.append(current_stage)
        transition_candidate = len(calls) > 1
        next_action = (
            "complete_stage5_component_ablation"
            if transition_candidate
            else "revise_hypothesis_faithful_implementation"
        )
        return {
            "experiment_backend": "codex",
            "experiment_id": "exp-stage5-terminal",
            "artifact_scope_id": "exp-stage5-terminal__scope",
            "host_transition_gate": {
                "current_stage": current_stage,
                "candidate_next_stage": "completed",
                "next_action": next_action,
                "stage_transition_candidate": transition_candidate,
                "gate_status": "ready" if transition_candidate else "blocked",
                "same_stage_repair_allowed": True,
                "missing_required_phase_records": ["stage_transition"],
            },
            "stage_snapshot": {
                "current_stage": current_stage,
                "candidate_next_stage": "completed",
                "next_action": next_action,
                "stage_transition_candidate": transition_candidate,
            },
            "experiment_state": {
                "current_stage": current_stage,
                "candidate_next_stage": "completed",
                "next_recommended_action": next_action,
                "stage_transition_candidate": transition_candidate,
            },
            "stages": {
                "execution": {
                    "run_id": "run-stage5-terminal",
                    "current_stage": current_stage,
                    "executor_session_index": 5,
                    "executor_attempt_index": len(calls),
                    "executor_session_reused": len(calls) > 1,
                }
            },
        }

    agent.run_full_pipeline = _fake_run_full_pipeline

    result = agent.run_stage_loop(
        hypothesis="Stage5 retry hypothesis",
        domain="protein_structure",
        user_goal="Keep stage5 open until the host gate is actually ready.",
        skip_execution=False,
        start_stage="stage5_component_ablation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    assert calls == [
        "stage5_component_ablation",
        "stage5_component_ablation",
    ]
    assert [item["transition_candidate"] for item in result["stage_loop"]["history"]] == [
        False,
        True,
    ]
    assert (
        result["stage_loop"]["history"][0]["host_next_action"]
        == "revise_hypothesis_faithful_implementation"
    )
    assert result["stage_loop"]["terminal_stage_ready"] is True
    assert result["stage_loop"]["stop_reason"] == (
        "terminal_stage_ready_for_completed_packaging"
    )


def test_codex_stage_loop_reuses_executor_session_within_same_scientific_stage(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    fake_runner = _SessionAwareReviewerRetryingMultiStageLoopDockerRunner(tmp_path)
    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=fake_runner,
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_stage_loop(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate all stages with stage-scoped executor sessions",
        skip_execution=False,
        start_stage="stage1_basic_validation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    stage_history = result["stage_loop"]["history"]

    assert fake_runner.unexpected_executor_run_container_calls == 0
    assert fake_runner.reviewer_container_runs == 6
    assert [item["stage_name"] for item in fake_runner.executor_session_starts] == [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ]
    assert [item["stage_name"] for item in fake_runner.executor_session_execs] == [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ]
    assert fake_runner.executor_session_execs[1]["container_name"] == (
        fake_runner.executor_session_execs[2]["container_name"]
    )
    assert fake_runner.executor_session_execs[2]["container_name"] != (
        fake_runner.executor_session_execs[3]["container_name"]
    )
    assert stage_history[1]["executor_session_reused"] is False
    assert stage_history[1]["executor_session_index"] == 2
    assert stage_history[2]["executor_session_reused"] is True
    assert stage_history[2]["executor_session_index"] == 2


def test_codex_stage_loop_reuses_same_executor_session_after_recoverable_timeout_within_stage(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    fake_runner = _SessionAwareTimeoutRecoveringReviewerRetryingMultiStageLoopDockerRunner(
        tmp_path
    )
    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=fake_runner,
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_stage_loop(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate all stages with timeout-preserved stage-scoped executor sessions",
        skip_execution=False,
        start_stage="stage1_basic_validation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    stage_history = result["stage_loop"]["history"]

    assert [item["current_stage"] for item in stage_history] == [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ]
    assert stage_history[1]["host_next_action"] == "complete_stage2_real_dataset_validation"
    assert stage_history[1]["executor_session_reused"] is False
    assert fake_runner.executor_session_execs[1]["container_name"] == (
        fake_runner.executor_session_execs[2]["container_name"]
    )
    assert [item["stage_name"] for item in fake_runner.executor_session_execs] == [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ]


def test_codex_stage_loop_commits_host_transition_checkpoint_before_launching_next_stage(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    class _CheckpointInspectingMultiStageLoopDockerRunner(_MultiStageLoopDockerRunner):
        def __init__(self, project_root: Path) -> None:
            super().__init__(project_root, executor_artifact_mode="canonical")
            self.stage2_checkpoint_snapshot: dict[str, str] = {}
            self.stage2_checkpoint_host_status: dict[str, str] = {}

        @staticmethod
        def _stage_from_prompt_text(prompt_text: str) -> str:
            marker = "Active stage:"
            for line in str(prompt_text or "").splitlines():
                if marker in line:
                    return (
                        line.split(marker, 1)[1].strip()
                        or "stage1_basic_validation"
                    )
            return "stage1_basic_validation"

        def run_container(
            self,
            *,
            image,
            mount_plan,
            inner_command,
            workdir="/workspace/project",
            remove_container=True,
            container_name=None,
            env=None,
            extra_args=None,
            timeout_seconds=900,
            stdin_text=None,
            stdout_path=None,
            stderr_path=None,
            dry_run=False,
        ):
            role = str(mount_plan.get("role", "") or "executor").strip().lower()
            stage_name = self._stage_from_prompt_text(str(stdin_text or ""))
            if (
                role == "executor"
                and stage_name == "stage2_real_dataset_validation"
                and not self.stage2_checkpoint_snapshot
            ):
                run_root = next(
                    (
                        path
                        for path in sorted(
                            (self.project_root / "experiment_results" / "codex_runs").iterdir()
                        )
                        if path.is_dir()
                    ),
                    None,
                )
                assert run_root is not None
                run_summary = json.loads(
                    (run_root / "run_summary.json").read_text(encoding="utf-8")
                )
                host_status = json.loads(
                    (run_root / "host_run_status.json").read_text(encoding="utf-8")
                )
                self.stage2_checkpoint_snapshot = {
                    "current_stage": str(
                        run_summary.get("stage_snapshot", {}).get("current_stage", "")
                        or ""
                    ),
                    "candidate_next_stage": str(
                        run_summary.get("stage_snapshot", {}).get(
                            "candidate_next_stage",
                            "",
                        )
                        or ""
                    ),
                    "next_action": str(
                        run_summary.get("stage_snapshot", {}).get("next_action", "")
                        or ""
                    ),
                }
                self.stage2_checkpoint_host_status = {
                    "current_stage": str(host_status.get("current_stage", "") or ""),
                    "host_next_action": str(
                        host_status.get("host_next_action", "") or ""
                    ),
                    "runtime_status": str(host_status.get("runtime_status", "") or ""),
                }
            return super().run_container(
                image=image,
                mount_plan=mount_plan,
                inner_command=inner_command,
                workdir=workdir,
                remove_container=remove_container,
                container_name=container_name,
                env=env,
                extra_args=extra_args,
                timeout_seconds=timeout_seconds,
                stdin_text=stdin_text,
                stdout_path=stdout_path,
                stderr_path=stderr_path,
                dry_run=dry_run,
            )

    runner = _CheckpointInspectingMultiStageLoopDockerRunner(tmp_path)
    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=runner,
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_stage_loop(
        hypothesis="Checkpoint transition hypothesis",
        domain="protein_structure",
        user_goal="Verify host checkpoint persistence before stage2 executor launch.",
        skip_execution=False,
        start_stage="stage1_basic_validation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    assert result["stage_loop"]["terminal_stage_ready"] is True
    assert runner.stage2_checkpoint_snapshot == {
        "current_stage": "stage2_real_dataset_validation",
        "candidate_next_stage": "stage3_systematic_tuning",
        "next_action": "continue_stage2_real_dataset_validation",
    }
    assert runner.stage2_checkpoint_host_status["current_stage"] == (
        "stage2_real_dataset_validation"
    )
    assert runner.stage2_checkpoint_host_status["host_next_action"] == (
        "continue_stage2_real_dataset_validation"
    )
    history_dir = tmp_path / "experiment_checkpoints" / "_experiment_stage_history"
    boundary_snapshots = sorted(
        history_dir.glob(
            "*__stage2_real_dataset_validation__boundary_snapshot.json"
        )
    )
    assert boundary_snapshots
    boundary_payload = json.loads(
        boundary_snapshots[-1].read_text(encoding="utf-8")
    )
    assert (
        boundary_payload["data"]["experiment_checkpoint_status"]
        == "stage_boundary_snapshot"
    )
    assert (
        boundary_payload["data"]["stage_boundary_source_stage"]
        == "stage1_basic_validation"
    )
    assert (
        boundary_payload["data"]["stage_boundary_target_stage"]
        == "stage2_real_dataset_validation"
    )
    assert (
        boundary_payload["data"]["follow_up_experiment_plan"]["start_stage"]
        == "stage2_real_dataset_validation"
    )
    assert (
        boundary_payload["data"]["follow_up_experiment_plan"][
            "recommended_next_action"
        ]
        == "continue_stage2_real_dataset_validation"
    )


def test_codex_stage_loop_real_pipeline_canonicalizes_final_follow_up_context_to_stage_loop_only(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_MultiStageLoopDockerRunner(
            tmp_path,
            executor_artifact_mode="canonical",
        ),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_stage_loop(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate all stages",
        skip_execution=False,
        start_stage="stage1_basic_validation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    follow_up_context = result["resume_context"]["follow_up_context"]
    execution_follow_up_context = result["stages"]["execution"]["current_stage_context"][
        "resume_context"
    ]["follow_up_context"]

    assert result["stage_snapshot"]["current_stage"] == "stage5_component_ablation"
    assert sorted(follow_up_context.keys()) == ["stage_loop"]
    assert sorted(execution_follow_up_context.keys()) == ["stage_loop"]
    assert [item["current_stage"] for item in follow_up_context["stage_loop"]["history"]] == [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ]
    assert follow_up_context["stage_loop"] == result["stage_loop"]
    assert execution_follow_up_context["stage_loop"] == result["stage_loop"]


def test_codex_executor_completed_or_stage_transition_claim_does_not_override_host_truth(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=_OverclaimingExecutorDockerRunner(
            tmp_path,
            executor_artifact_mode="canonical",
        ),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]
    stage_snapshot = result["stage_snapshot"]
    experiment_state = result["experiment_state"]

    assert execution_stage["status"] == "completed"
    assert execution_stage["artifact_validation"]["ready"] is True
    assert execution_stage["reviewer"]["verdict"] == "pass"
    assert stage_snapshot["current_stage"] == "stage1_basic_validation"
    assert stage_snapshot["candidate_next_stage"] == "stage2_real_dataset_validation"
    assert stage_snapshot["next_action"] == "complete_stage1_basic_validation"
    assert stage_snapshot["stage_transition_candidate"] is True
    assert stage_snapshot["current_stage_exit_ready"] is False
    assert stage_snapshot["completed_stages"] == []
    assert experiment_state["current_stage"] == "stage1_basic_validation"
    assert experiment_state["candidate_next_stage"] == "stage2_real_dataset_validation"
    assert experiment_state["next_recommended_action"] == "complete_stage1_basic_validation"
    assert experiment_state["stage_transition_candidate"] is True
    assert experiment_state["current_stage_exit_ready"] is False
    assert experiment_state["completed_stages"] == []
    assert execution_stage["host_status"]["host_next_action"] == (
        "complete_stage1_basic_validation"
    )
    assert execution_stage["experiment_state"]["stage_phase_sequence"][
        "recorded_sequence"
    ] == ["implementation_review"]
    assert execution_stage["experiment_state"]["stage_phase_sequence"][
        "missing_required_phase_records"
    ] == ["stage_transition"]


def test_codex_experiment_agent_keeps_runtime_canonical_paths_when_executor_reports_stage_local_artifacts(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")

    fake_docker_runner = _StageArtifactFakeDockerRunner(
        tmp_path,
        executor_artifact_mode="stage_local",
    )
    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=fake_docker_runner,
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
    )

    execution_stage = result["stages"]["execution"]
    artifact_scope_id = execution_stage["artifact_scope_id"]
    artifact_layout = execution_stage["artifact_layout"]
    reviewer_input = json.loads(
        Path(execution_stage["reviewer"]["input_package_json"]).read_text(
            encoding="utf-8"
        )
    )
    persisted_validation = json.loads(
        Path(execution_stage["artifacts"]["artifact_validation_summary_json"]).read_text(
            encoding="utf-8"
        )
    )

    assert artifact_layout["executor_reported_artifact_paths"]["metrics_json"].endswith(
        f"/results/{artifact_scope_id}/stage1/metrics.json"
    )
    assert artifact_layout["canonical_container_paths"]["metrics_json"].endswith(
        f"/results/{artifact_scope_id}/metrics.json"
    )
    assert reviewer_input["canonical_artifact_paths"]["metrics_json"].endswith(
        f"/results/{artifact_scope_id}/metrics.json"
    )
    assert execution_stage["artifact_probe"]["details"]["metrics_json"]["path"].endswith(
        f"results\\{artifact_scope_id}\\metrics.json"
    )
    assert persisted_validation["canonical_artifact_paths"]["metrics_json"].endswith(
        f"/results/{artifact_scope_id}/metrics.json"
    )


def test_codex_experiment_agent_resume_policy_uses_fresh_container_and_new_invocation(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "dry_run")

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    initial = agent.run_full_pipeline(
        hypothesis="Resume hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=True,
    )
    resumed = agent.run_full_pipeline(
        hypothesis="Resume hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=True,
        resume_from=initial["experiment_id"],
        sandbox_mode="reuse",
    )

    initial_execution = initial["stages"]["execution"]
    resumed_execution = resumed["stages"]["execution"]
    resume_policy = resumed_execution["resume_policy"]
    host_status = resumed_execution["host_status"]
    current_stage_context = resumed_execution["current_stage_context"]

    assert initial_execution["run_id"] == resumed_execution["run_id"]
    assert initial_execution["executor_session_index"] == 1
    assert resumed_execution["executor_session_index"] == 2
    assert resumed_execution["executor_attempt_index"] == 2
    assert resumed_execution["reviewer_round_index"] == 2
    assert Path(initial_execution["artifacts"]["prompt_txt"]).exists()
    assert Path(resumed_execution["artifacts"]["prompt_txt"]).exists()
    assert resumed_execution["artifacts"]["prompt_txt"] != initial_execution["artifacts"]["prompt_txt"]
    assert resume_policy["resume_requested"] is True
    assert resume_policy["resume_mode"] == "fresh_container_resume"
    assert resume_policy["requested_sandbox_mode"] == "reuse"
    assert resume_policy["effective_sandbox_mode"] == "new"
    assert resume_policy["fresh_container_required"] is True
    assert resume_policy["existing_run_state_detected"] is True
    assert resume_policy["executor_session_index"] == 2
    assert resume_policy["executor_attempt_index"] == 2
    assert resume_policy["reviewer_round_index"] == 2
    assert resume_policy["host_state_reuse"]["results_scope_root"] is True
    assert resume_policy["host_state_reuse"]["codex_run_shared_state"] is True
    assert resume_policy["host_state_reuse"]["ai4s_datasets_root"] is True
    assert resume_policy["host_state_reuse"]["workspace_copy"] is False
    assert resume_policy["host_state_reuse"]["codex_home"] is False
    assert resume_policy["host_state_reuse"]["executor_logs"] is False
    assert resume_policy["host_state_reuse"]["reviewer_output"] is False
    assert host_status["resume_mode"] == "fresh_container_resume"
    assert host_status["executor_session_index"] == 2
    assert host_status["executor_attempt_index"] == 2
    assert host_status["reviewer_round_index"] == 2
    assert current_stage_context["resume_policy"]["resume_mode"] == "fresh_container_resume"
    assert current_stage_context["resume_policy"]["host_state_reuse"]["workspace_copy"] is False


def test_codex_inspect_session_strategy_reports_fresh_container_resume_boundary(
    tmp_path,
):
    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    strategy = agent.inspect_session_strategy(
        hypothesis="Resume hypothesis",
        domain="protein_structure",
        resume_from="exp-1",
    )

    assert strategy["selected_mode"] == "new"
    assert strategy["reuse_available"] is False
    assert strategy["force_new_required"] is True
    assert strategy["strategy_reason"] == "codex_fresh_container_required"
    assert strategy["resume_policy"]["resume_requested"] is True
    assert strategy["resume_policy"]["resume_mode"] == "fresh_container_resume_without_prior_run"
    assert strategy["resume_policy"]["fresh_container_required"] is True
    assert strategy["resume_policy"]["host_state_reuse"]["workspace_copy"] is False


def test_codex_resume_adopts_completed_uncommitted_executor_output_before_rerun(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.chdir(tmp_path)

    hypothesis = "Adopt completed executor output on resume"
    experiment_id = "exp_resume_adopt"
    fingerprint = CodexExperimentAgent._fingerprint_hypothesis(hypothesis)
    artifact_scope_id = f"{experiment_id}__{fingerprint}"
    run_id = CodexExperimentAgent._build_run_id(experiment_id, fingerprint)
    run_root = tmp_path / "experiment_results" / "codex_runs" / run_id
    (run_root / "shared").mkdir(parents=True, exist_ok=True)

    runner = _AdoptingResumeDockerRunner(tmp_path)
    runner.last_stdin_text = f"Artifact scope id: {artifact_scope_id}\n"
    runner._write_stage1_artifacts()
    source_payload = runner._build_output_payload()
    source_payload["artifact_scope_id"] = artifact_scope_id

    source_attempt_root = run_root / "executor" / "session_03" / "attempt_01"
    (source_attempt_root / "output").mkdir(parents=True, exist_ok=True)
    (source_attempt_root / "logs").mkdir(parents=True, exist_ok=True)
    (source_attempt_root / "output" / "final_message.json").write_text(
        json.dumps(source_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (source_attempt_root / "output" / "parsed_output.json").write_text(
        json.dumps(source_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (source_attempt_root / "logs" / "stdout.txt").write_text(
        '{"event":"adopted"}\n',
        encoding="utf-8",
    )
    (source_attempt_root / "logs" / "stderr.txt").write_text(
        "",
        encoding="utf-8",
    )
    (source_attempt_root / "logs" / "events.jsonl").write_text(
        '{"event":"adopted"}\n',
        encoding="utf-8",
    )

    for round_index in (1, 2):
        (run_root / "reviewer" / f"round_{round_index:02d}" / "output").mkdir(
            parents=True,
            exist_ok=True,
        )

    stale_host_status = {
        "run_id": run_id,
        "checkpoint_experiment_id": experiment_id,
        "artifact_scope_id": artifact_scope_id,
        "current_stage": "stage1_basic_validation",
        "status": "timeout",
        "runtime_status": "timeout",
        "artifact_status": "pending",
        "artifact_probe_status": "not_ready",
        "artifact_validation_status": "not_ready",
        "metric_status": "missing_or_invalid",
        "reviewer_status": "skeleton_prepared",
        "reviewer_verdict": "",
        "implementation_review_gate_status": "",
        "implementation_review_verdict": "",
        "host_next_action": "inspect_codex_runtime_failure",
        "host_transition_gate_status": "blocked",
        "executor_session_index": 3,
        "executor_attempt_index": 1,
        "reviewer_round_index": 2,
    }
    (run_root / "host_run_status.json").write_text(
        json.dumps(stale_host_status, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    active_executor_session_path = build_codex_shared_active_executor_session_path(
        run_id,
        project_root=tmp_path,
    )
    active_executor_session_path.write_text(
        json.dumps(
            {
                "schema_version": "codex_active_executor_session_v1",
                "session_status": "active",
                "run_id": run_id,
                "current_stage": "stage1_basic_validation",
                "container_name": (
                    f"codex-session-executor-{run_id}-stage1_basic_validation-03"
                ),
                "executor_session_index": 3,
                "executor_attempt_index": 1,
                "started_at": "2026-04-30T10:00:00Z",
                "heartbeat_at": "2026-04-30T10:00:05Z",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=runner,
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis=hypothesis,
        domain="protein_structure",
        user_goal="Resume from completed executor output without rerunning stage1 execution.",
        skip_execution=False,
        resume_from=experiment_id,
        start_stage="stage1_basic_validation",
    )

    execution_stage = result["stages"]["execution"]
    assert runner.executor_run_calls == 0
    assert runner.reviewer_run_calls == 1
    assert execution_stage["executor_session_index"] == 3
    assert execution_stage["executor_attempt_index"] == 2
    assert execution_stage["docker_result"]["adopted_from_executor_session_index"] == 3
    assert execution_stage["docker_result"]["adopted_from_executor_attempt_index"] == 1
    assert (
        execution_stage["resume_policy"]["adopted_completed_executor_attempt"]
        == {"executor_session_index": 3, "executor_attempt_index": 1}
    )
    assert execution_stage["runtime_status"] == "completed"
    assert execution_stage["host_status"]["runtime_status"] == "completed"
    assert execution_stage["host_status"]["host_next_action"] == (
        "complete_stage1_basic_validation"
    )
    assert runner.cleaned_session_container_names == [
        f"codex-session-executor-{run_id}-stage1_basic_validation-03"
    ]
    assert not active_executor_session_path.exists()
    assert Path(execution_stage["artifacts"]["final_output_json"]).exists()
    assert Path(execution_stage["artifacts"]["parsed_output_json"]).exists()


def test_codex_effective_stage_hypothesis_uses_latest_committed_prior_stage_record(
    tmp_path,
):
    agent = object.__new__(CodexExperimentAgent)
    agent.project_root = tmp_path

    run_id = "run-refined-hypothesis"
    refined_hypothesis = "Refined stage4 hypothesis"
    stage4_record_path = build_codex_stage_record_path(
        run_id,
        "stage4_research_exploration",
        project_root=tmp_path,
    )
    stage4_record_path.parent.mkdir(parents=True, exist_ok=True)
    stage4_record_path.write_text(
        json.dumps(
            {
                "schema_version": "stage_material_record_v1",
                "stage_name": "stage4_research_exploration",
                "exit_hypothesis": refined_hypothesis,
                "carryover_manifest": {
                    "stage_transition_committed": True,
                },
                "hypothesis_submission": {
                    "status": "committed",
                    "committed_hypothesis": refined_hypothesis,
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    resolved_hypothesis = agent._resolve_effective_stage_hypothesis(
        hypothesis="Original experiment hypothesis",
        requested_stage="stage5_component_ablation",
        run_id=run_id,
        follow_up_context={},
    )

    assert resolved_hypothesis == refined_hypothesis


def test_codex_resume_adopts_completed_uncommitted_stage_centric_executor_output_before_rerun(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.chdir(tmp_path)

    hypothesis = "Adopt completed stage-centric executor output on resume"
    experiment_id = "exp_resume_stage_adopt"
    fingerprint = CodexExperimentAgent._fingerprint_hypothesis(hypothesis)
    artifact_scope_id = f"{experiment_id}__{fingerprint}"
    run_id = CodexExperimentAgent._build_run_id(experiment_id, fingerprint)
    run_root = tmp_path / "experiment_results" / "codex_runs" / run_id
    (run_root / "shared").mkdir(parents=True, exist_ok=True)

    runner = _AdoptingResumeDockerRunner(tmp_path)
    runner.last_stdin_text = f"Artifact scope id: {artifact_scope_id}\n"
    runner._write_stage1_artifacts()
    source_payload = runner._build_output_payload()
    source_payload["artifact_scope_id"] = artifact_scope_id

    source_attempt_root = (
        run_root
        / "stages"
        / "stage1_basic_validation"
        / "executor"
        / "attempt_01"
    )
    (source_attempt_root / "output").mkdir(parents=True, exist_ok=True)
    (source_attempt_root / "logs").mkdir(parents=True, exist_ok=True)
    (source_attempt_root / "output" / "final_message.json").write_text(
        json.dumps(source_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (source_attempt_root / "output" / "parsed_output.json").write_text(
        json.dumps(source_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (source_attempt_root / "logs" / "stdout.txt").write_text(
        '{"event":"adopted"}\n',
        encoding="utf-8",
    )
    (source_attempt_root / "logs" / "stderr.txt").write_text("", encoding="utf-8")
    (source_attempt_root / "logs" / "events.jsonl").write_text(
        '{"event":"adopted"}\n',
        encoding="utf-8",
    )

    for review_index in (1, 2):
        (
            run_root
            / "stages"
            / "stage1_basic_validation"
            / "reviewer"
            / f"review_{review_index:02d}"
            / "output"
        ).mkdir(parents=True, exist_ok=True)

    stale_host_status = {
        "run_id": run_id,
        "checkpoint_experiment_id": experiment_id,
        "artifact_scope_id": artifact_scope_id,
        "current_stage": "stage1_basic_validation",
        "status": "timeout",
        "runtime_status": "timeout",
        "artifact_status": "pending",
        "artifact_probe_status": "not_ready",
        "artifact_validation_status": "not_ready",
        "metric_status": "missing_or_invalid",
        "reviewer_status": "skeleton_prepared",
        "reviewer_verdict": "",
        "implementation_review_gate_status": "",
        "implementation_review_verdict": "",
        "host_next_action": "inspect_codex_runtime_failure",
        "host_transition_gate_status": "blocked",
        "executor_session_index": 3,
        "executor_attempt_index": 1,
        "reviewer_round_index": 2,
    }
    (run_root / "host_run_status.json").write_text(
        json.dumps(stale_host_status, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    active_executor_session_path = build_codex_shared_active_executor_session_path(
        run_id,
        project_root=tmp_path,
    )
    active_executor_session_path.write_text(
        json.dumps(
            {
                "schema_version": "codex_active_executor_session_v1",
                "session_status": "active",
                "run_id": run_id,
                "current_stage": "stage1_basic_validation",
                "container_name": (
                    f"codex-session-executor-{run_id}-stage1_basic_validation-03"
                ),
                "executor_session_index": 3,
                "executor_attempt_index": 1,
                "started_at": "2026-04-30T10:00:00Z",
                "heartbeat_at": "2026-04-30T10:00:05Z",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=runner,
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis=hypothesis,
        domain="protein_structure",
        user_goal="Resume from completed executor output without rerunning stage1 execution.",
        skip_execution=False,
        resume_from=experiment_id,
        start_stage="stage1_basic_validation",
    )

    execution_stage = result["stages"]["execution"]
    assert runner.executor_run_calls == 0
    assert runner.reviewer_run_calls == 1
    assert execution_stage["executor_session_index"] == 3
    assert execution_stage["executor_attempt_index"] == 2
    assert execution_stage["docker_result"]["adopted_from_executor_session_index"] == 3
    assert execution_stage["docker_result"]["adopted_from_executor_attempt_index"] == 1
    assert (
        execution_stage["resume_policy"]["adopted_completed_executor_attempt"]
        == {"executor_session_index": 3, "executor_attempt_index": 1}
    )


def test_codex_experiment_agent_follow_up_overrides_force_live_run_and_sandbox(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "dry_run")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")

    fake_docker_runner = _StageArtifactFakeDockerRunner(
        tmp_path,
        executor_artifact_mode="canonical",
    )
    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=fake_docker_runner,
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = agent.run_full_pipeline(
        hypothesis="Override hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        skip_execution=False,
        follow_up_context={
            "codex_execution_mode_override": "live",
            "codex_sandbox_override": "danger-full-access",
        },
    )

    execution_stage = result["stages"]["execution"]

    assert result["experiment_id"].startswith("protein_structure_")
    assert "shadow_run" not in result
    assert execution_stage["status"] == "completed"
    assert execution_stage["codex_sandbox"] == "danger-full-access"
    assert execution_stage["docker_result"]["execution_status"] == "completed"
    assert "shadow_run" not in execution_stage
    assert "--dangerously-bypass-approvals-and-sandbox" in fake_docker_runner.last_inner_command
    assert "--sandbox" not in fake_docker_runner.last_inner_command
    assert "shadow_run_context" not in execution_stage["current_stage_context"]
    assert (
        execution_stage["current_stage_context"]["resolved_sandbox"]
        == "danger-full-access"
    )


def test_codex_experiment_agent_current_stage_context_uses_canonical_resume_context(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "dry_run")

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    stage_loop = {
        "mode": "host_auto_transition",
        "history": [
            {
                "current_stage": "stage1_basic_validation",
                "next_stage": "stage2_real_dataset_validation",
                "host_next_action": "complete_stage1_basic_validation",
            }
        ],
        "terminal_stage_ready": False,
    }
    result = agent.run_full_pipeline(
        hypothesis="Stage2 hypothesis",
        domain="protein_structure",
        user_goal="Validate stage2",
        skip_execution=True,
        resume_from="exp-1",
        start_stage="stage2_real_dataset_validation",
        follow_up_context={
            "requested_stage": "stage2_real_dataset_validation",
            "follow_up_intent": "resume_stage_contract_retry",
            "recommended_next_action": "continue_stage2_real_dataset_validation",
            "state_aware_route": "stage_contract_incomplete",
            "stage_loop": stage_loop,
            "prior_stage_summary": {
                "current_stage": "stage1_basic_validation",
            },
            "stage_loop_context": {
                "previous_stage": "stage1_basic_validation",
                "next_stage": "stage2_real_dataset_validation",
                "host_auto_transition": True,
            },
        },
    )

    execution_stage = result["stages"]["execution"]
    canonical_resume_context = result[EXPERIMENT_EXECUTION_PACKAGE_KEY]["resume_context"]

    assert execution_stage["current_stage_context"]["resume_context"] == canonical_resume_context
    assert canonical_resume_context["requested_stage"] == "stage2_real_dataset_validation"
    assert (
        canonical_resume_context["recommended_next_action"]
        == "continue_stage2_real_dataset_validation"
    )
    assert canonical_resume_context["state_aware_route"] == "stage_contract_incomplete"
    assert canonical_resume_context["stage_loop"] == stage_loop
    assert "follow_up_context" not in canonical_resume_context


def test_codex_stage_loop_host_auto_transition_advances_through_scientific_stages():
    agent = object.__new__(CodexExperimentAgent)
    calls: list[str] = []
    follow_up_contexts: list[dict] = []
    stage_order = [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ]
    next_stage_map = {
        "stage1_basic_validation": "stage2_real_dataset_validation",
        "stage2_real_dataset_validation": "stage3_systematic_tuning",
        "stage3_systematic_tuning": "stage4_research_exploration",
        "stage4_research_exploration": "stage5_component_ablation",
        "stage5_component_ablation": "completed",
    }

    def _fake_run_full_pipeline(**kwargs):
        current_stage = kwargs.get("start_stage") or "stage1_basic_validation"
        calls.append(current_stage)
        follow_up_contexts.append(
            dict(kwargs.get("follow_up_context") or {})
            if isinstance(kwargs.get("follow_up_context"), dict)
            else {}
        )
        next_stage = next_stage_map[current_stage]
        transition_candidate = next_stage != "completed"
        next_action = (
            f"complete_{current_stage}"
            if transition_candidate
            else "complete_stage5_component_ablation"
        )
        return {
            "experiment_backend": "codex",
            "experiment_id": "exp-loop",
            "artifact_scope_id": "exp-loop__scope",
            "host_transition_gate": {
                "current_stage": current_stage,
                "candidate_next_stage": next_stage,
                "next_action": next_action,
                "stage_transition_candidate": transition_candidate,
                "gate_status": "ready" if transition_candidate else "pending",
                "route_reason": (
                    "transition_ready"
                    if transition_candidate
                    else "completed_packaging_ready"
                ),
                "missing_required_phase_records": (
                    ["stage_transition"] if transition_candidate else []
                ),
            },
            "stage_snapshot": {
                "current_stage": current_stage,
                "candidate_next_stage": next_stage,
                "next_action": next_action,
                "stage_transition_candidate": transition_candidate,
            },
            "experiment_state": {
                "current_stage": current_stage,
                "candidate_next_stage": next_stage,
                "next_recommended_action": next_action,
                "stage_transition_candidate": transition_candidate,
            },
            "resume_context": {
                "follow_up_context": (
                    dict(kwargs.get("follow_up_context") or {})
                    if isinstance(kwargs.get("follow_up_context"), dict)
                    else {}
                ),
            },
            "stages": {
                "execution": {
                    "run_id": "run-loop",
                    "current_stage": current_stage,
                    "host_transition_gate": {
                        "current_stage": current_stage,
                        "candidate_next_stage": next_stage,
                        "next_action": next_action,
                        "stage_transition_candidate": transition_candidate,
                        "gate_status": "ready" if transition_candidate else "pending",
                        "route_reason": (
                            "transition_ready"
                            if transition_candidate
                            else "completed_packaging_ready"
                        ),
                        "missing_required_phase_records": (
                            ["stage_transition"] if transition_candidate else []
                        ),
                    },
                    "current_stage_context": {
                        "resume_context": {
                            "follow_up_context": (
                                dict(kwargs.get("follow_up_context") or {})
                                if isinstance(kwargs.get("follow_up_context"), dict)
                                else {}
                            ),
                        }
                    },
                    "artifact_validation": {"ready": True},
                    "implementation_review": {"gate_status": "passed"},
                }
            },
        }

    agent.run_full_pipeline = _fake_run_full_pipeline

    result = agent.run_stage_loop(
        hypothesis="loop hypothesis",
        domain="protein_structure",
        user_goal="validate all stages",
        skip_execution=False,
        start_stage="stage1_basic_validation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    assert calls == stage_order
    assert follow_up_contexts[1]["stage_loop"]["history"][0]["current_stage"] == (
        "stage1_basic_validation"
    )
    assert follow_up_contexts[1]["stage_loop"]["history"][0]["next_stage"] == (
        "stage2_real_dataset_validation"
    )
    assert result["stage_snapshot"]["current_stage"] == "stage5_component_ablation"
    assert result["stage_loop"]["mode"] == "host_auto_transition"
    assert result["stage_loop"]["terminal_stage_ready"] is True
    assert (
        result["stage_loop"]["stop_reason"]
        == "terminal_stage_ready_for_completed_packaging"
    )
    assert [item["current_stage"] for item in result["stage_loop"]["history"]] == stage_order
    assert result["stage_loop"]["history"][-1]["next_stage"] == "completed"
    assert [
        item["current_stage"]
        for item in result["resume_context"]["follow_up_context"]["stage_loop"]["history"]
    ] == stage_order


def test_codex_stage_loop_skip_execution_does_not_self_loop_same_stage():
    agent = object.__new__(CodexExperimentAgent)
    calls: list[str] = []

    def _fake_run_full_pipeline(**kwargs):
        current_stage = kwargs.get("start_stage") or "stage1_basic_validation"
        calls.append(current_stage)
        return {
            "experiment_backend": "codex",
            "experiment_id": "exp-preflight",
            "artifact_scope_id": "exp-preflight__scope",
            "stage_snapshot": {
                "current_stage": current_stage,
                "candidate_next_stage": "stage2_real_dataset_validation",
                "next_action": "prepare_codex_execution_follow_up",
                "stage_transition_candidate": False,
            },
            "experiment_state": {
                "current_stage": current_stage,
                "candidate_next_stage": "stage2_real_dataset_validation",
                "next_recommended_action": "prepare_codex_execution_follow_up",
                "stage_transition_candidate": False,
            },
            "resume_context": {},
            "stages": {
                "execution": {
                    "run_id": "run-preflight",
                    "current_stage": current_stage,
                    "artifact_validation": {"ready": False},
                    "implementation_review": {},
                }
            },
        }

    agent.run_full_pipeline = _fake_run_full_pipeline

    result = agent.run_stage_loop(
        hypothesis="preflight hypothesis",
        domain="protein_structure",
        user_goal="prepare only once",
        skip_execution=True,
        start_stage="stage1_basic_validation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    assert calls == ["stage1_basic_validation"]
    assert result["stage_loop"]["mode"] == "single_stage"
    assert result["stage_loop"]["stop_reason"] == "single_stage_mode"
    assert len(result["stage_loop"]["history"]) == 1
    assert result["stage_loop"]["history"][0]["executor_session_index"] == 0


def test_codex_stage_loop_resume_short_circuits_when_persisted_terminal_truth_is_ready(
    tmp_path,
):
    agent = object.__new__(CodexExperimentAgent)
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    hypothesis = "Persisted terminal-ready hypothesis"
    experiment_id = "exp-terminal-ready"
    hypothesis_fingerprint = CodexExperimentAgent._fingerprint_hypothesis(hypothesis)
    run_id = CodexExperimentAgent._build_run_id(experiment_id, hypothesis_fingerprint)
    run_root = tmp_path / "experiment_results" / "codex_runs" / run_id
    (run_root / "shared").mkdir(parents=True, exist_ok=True)

    persisted_result = {
        "experiment_id": experiment_id,
        "artifact_scope_id": f"{experiment_id}__{hypothesis_fingerprint}",
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
        },
        "host_transition_gate": {
            "current_stage": "stage5_component_ablation",
            "candidate_next_stage": "completed",
            "next_action": "complete_stage5_component_ablation",
            "stage_transition_candidate": True,
            "gate_status": "ready",
            "missing_required_phase_records": ["stage_transition"],
        },
        "stage_snapshot": {
            "current_stage": "stage5_component_ablation",
            "candidate_next_stage": "completed",
            "next_action": "complete_stage5_component_ablation",
            "stage_transition_candidate": True,
            "completed_stages": [
                "stage1_basic_validation",
                "stage2_real_dataset_validation",
                "stage3_systematic_tuning",
                "stage4_research_exploration",
            ],
        },
        "experiment_state": {
            "host_transition_gate": {
                "current_stage": "stage5_component_ablation",
                "candidate_next_stage": "completed",
                "next_action": "complete_stage5_component_ablation",
                "stage_transition_candidate": True,
                "gate_status": "ready",
                "missing_required_phase_records": ["stage_transition"],
            }
        },
        "stages": {
            "execution": {
                "run_id": run_id,
                "executor_session_index": 9,
                "executor_attempt_index": 1,
                "executor_session_reused": False,
                "supervision_state": {
                    "state_machine_version": "phase1_supervision_v1",
                    "stage_phase_fsm": {
                        "sequence": [
                            "implementation_review",
                            "artifact_validation",
                            "stage_transition",
                        ],
                        "current_stage": "stage5_component_ablation",
                        "stages": {
                            "stage5_component_ablation": {
                                "required_sequence": [
                                    "implementation_review",
                                    "artifact_validation",
                                    "stage_transition",
                                ],
                                "recorded_sequence": [
                                    "implementation_review",
                                    "artifact_validation",
                                ],
                                "sequence_completed": False,
                            }
                        },
                    },
                },
                "host_status": {
                    "run_id": run_id,
                    "host_next_action": "complete_stage5_component_ablation",
                    "host_transition_gate_status": "ready",
                },
            }
        },
        "stage_loop": {
            "mode": "host_auto_transition",
            "max_iterations": 12,
            "history": [
                {
                    "iteration": 1,
                    "current_stage": "stage5_component_ablation",
                    "next_stage": "completed",
                    "transition_candidate": True,
                    "host_next_action": "complete_stage5_component_ablation",
                    "experiment_id": experiment_id,
                    "artifact_scope_id": f"{experiment_id}__{hypothesis_fingerprint}",
                    "executor_session_index": 9,
                    "executor_attempt_index": 1,
                    "executor_session_reused": False,
                }
            ],
            "stop_reason": "terminal_stage_ready_for_completed_packaging",
            "terminal_stage_ready": True,
            "visited_stages": ["stage5_component_ablation"],
        },
    }
    (run_root / "run_summary.json").write_text(
        json.dumps(persisted_result, indent=2),
        encoding="utf-8",
    )
    build_codex_run_host_status_path(
        run_id,
        project_root=tmp_path,
    ).write_text(
        json.dumps(
            {
                "run_id": run_id,
                "artifact_scope_id": f"{experiment_id}__{hypothesis_fingerprint}",
                "current_stage": "stage5_component_ablation",
                "status": "completed",
                "runtime_status": "completed",
                "artifact_status": "schema_valid",
                "metric_status": "validated",
                "host_next_action": "return_structured_experiment_result",
                "host_transition_gate_status": "ready",
                "executor_session_index": 9,
                "executor_attempt_index": 1,
                "executor_session_reused": False,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    for stage_name in (
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
    ):
        stage_record_path = build_codex_stage_record_path(
            run_id,
            stage_name,
            project_root=tmp_path,
        )
        stage_record_path.parent.mkdir(parents=True, exist_ok=True)
        stage_record_path.write_text(
            json.dumps(
                {
                    "schema_version": "stage_material_record_v1",
                    "stage_name": stage_name,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def _unexpected_run_full_pipeline(**kwargs):
        raise AssertionError("run_full_pipeline should not be called")

    agent.run_full_pipeline = _unexpected_run_full_pipeline

    result = agent.run_stage_loop(
        hypothesis=hypothesis,
        domain="protein_structure",
        user_goal="Reuse persisted terminal truth",
        skip_execution=False,
        resume_from=experiment_id,
        start_stage="stage5_component_ablation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    assert result["stage_snapshot"]["next_action"] == "return_structured_experiment_result"
    assert result["stage_snapshot"]["completed_stages"] == [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
        "stage3_systematic_tuning",
        "stage4_research_exploration",
        "stage5_component_ablation",
    ]
    assert result["host_transition_gate"]["route_reason"] == "completed_packaging_ready"
    assert result["stage_loop"]["terminal_stage_ready"] is True
    assert result["final_closure"]["schema_version"] == "paper_ready_final_closure_v1"
    assert result["stages"]["execution"]["runtime_status"] == "completed"
    assert result["stages"]["execution"]["artifact_status"] == "schema_valid"
    assert json.loads(
        (run_root / "run_summary.json").read_text(encoding="utf-8")
    )["stage_snapshot"]["completed_stages"][-1] == "stage5_component_ablation"


def test_codex_stage_loop_prefers_host_transition_gate_over_drifted_stage_views():
    agent = object.__new__(CodexExperimentAgent)
    calls: list[str] = []
    follow_up_contexts: list[dict] = []

    def _fake_run_full_pipeline(**kwargs):
        current_stage = kwargs.get("start_stage") or "stage1_basic_validation"
        calls.append(current_stage)
        follow_up_contexts.append(
            dict(kwargs.get("follow_up_context") or {})
            if isinstance(kwargs.get("follow_up_context"), dict)
            else {}
        )
        next_stage = (
            "stage2_real_dataset_validation"
            if current_stage == "stage1_basic_validation"
            else "completed"
        )
        gate_next_action = (
            "complete_stage1_basic_validation"
            if current_stage == "stage1_basic_validation"
            else "complete_stage2_real_dataset_validation"
        )
        host_transition_gate = {
            "current_stage": current_stage,
            "candidate_next_stage": next_stage,
            "next_action": gate_next_action,
            "stage_transition_candidate": True,
            "gate_status": "ready",
        }
        return {
            "experiment_backend": "codex",
            "experiment_id": "exp-loop",
            "artifact_scope_id": "exp-loop__scope",
            "host_transition_gate": host_transition_gate,
            "stage_snapshot": {
                "current_stage": current_stage,
                "candidate_next_stage": next_stage,
                "next_action": "stale_stage_snapshot_action",
                "stage_transition_candidate": False,
            },
            "experiment_state": {
                "current_stage": current_stage,
                "candidate_next_stage": next_stage,
                "next_recommended_action": "stale_experiment_state_action",
                "stage_transition_candidate": False,
            },
            "resume_context": {
                "follow_up_context": (
                    dict(kwargs.get("follow_up_context") or {})
                    if isinstance(kwargs.get("follow_up_context"), dict)
                    else {}
                ),
            },
            "stages": {
                "execution": {
                    "run_id": "run-loop",
                    "current_stage": current_stage,
                    "current_stage_context": {
                        "resume_context": {
                            "follow_up_context": (
                                dict(kwargs.get("follow_up_context") or {})
                                if isinstance(kwargs.get("follow_up_context"), dict)
                                else {}
                            ),
                        }
                    },
                    "host_transition_gate": dict(host_transition_gate),
                    "artifact_validation": {"ready": True},
                    "implementation_review": {"gate_status": "passed"},
                }
            },
        }

    agent.run_full_pipeline = _fake_run_full_pipeline

    result = agent.run_stage_loop(
        hypothesis="loop hypothesis",
        domain="protein_structure",
        user_goal="validate host transition gate",
        skip_execution=False,
        start_stage="stage1_basic_validation",
        stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
    )

    assert calls == [
        "stage1_basic_validation",
        "stage2_real_dataset_validation",
    ]
    assert (
        follow_up_contexts[1]["stage_loop"]["history"][0]["host_next_action"]
        == "complete_stage1_basic_validation"
    )
    assert result["stage_loop"]["terminal_stage_ready"] is True
    assert result["stage_loop"]["history"][0]["transition_candidate"] is True


def test_codex_stage_loop_blocks_when_foreign_host_lock_is_active(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "dry_run")

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    hypothesis = "Lock contention hypothesis"
    experiment_id = "exp_lock_contention"
    run_id = agent._build_run_id(
        experiment_id,
        agent._fingerprint_hypothesis(hypothesis),
    )
    active_lock_path = build_codex_shared_active_host_run_path(
        run_id,
        project_root=tmp_path,
    )
    active_lock_path.parent.mkdir(parents=True, exist_ok=True)
    active_lock_path.write_text(
        json.dumps(
            {
                "schema_version": "codex_active_host_run_v1",
                "lock_status": "active",
                "run_id": run_id,
                "owner_pid": 424242,
                "current_stage": "stage2_real_dataset_validation",
                "loop_mode": "host_auto_transition",
                "started_at": "2026-04-30T10:00:00Z",
                "heartbeat_at": "2026-04-30T10:00:05Z",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        agent,
        "_active_host_run_owner_pid_is_live",
        lambda pid: True,
    )

    with pytest.raises(RuntimeError, match="Active host run lock is already held"):
        agent.run_stage_loop(
            hypothesis=hypothesis,
            domain="protein_structure",
            user_goal="Resume the locked run.",
            skip_execution=True,
            resume_from=experiment_id,
            start_stage="stage2_real_dataset_validation",
            stage_policy={"codex_stage_loop_mode": "host_auto_transition"},
        )


def test_codex_stage_loop_clears_active_host_lock_after_successful_return(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "dry_run")

    agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=CodexDockerRunner(binary_parts=["docker"]),
    )
    agent.project_root = tmp_path
    agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    agent.results_dir.mkdir(parents=True, exist_ok=True)

    hypothesis = "Lock release hypothesis"
    experiment_id = "exp_lock_release"
    run_id = agent._build_run_id(
        experiment_id,
        agent._fingerprint_hypothesis(hypothesis),
    )
    active_lock_path = build_codex_shared_active_host_run_path(
        run_id,
        project_root=tmp_path,
    )

    result = agent.run_stage_loop(
        hypothesis=hypothesis,
        domain="protein_structure",
        user_goal="Run one dry-run stage and release the host lock.",
        skip_execution=True,
        resume_from=experiment_id,
        start_stage="stage1_basic_validation",
    )

    assert result["experiment_id"] == experiment_id
    assert not active_lock_path.exists()


def test_codex_resume_reuses_persisted_executor_session_from_shared_state(
    tmp_path,
    monkeypatch,
):
    _prepare_minimal_repo(tmp_path)
    monkeypatch.setattr(ExperimentConfig, "CODEX_EXECUTION_MODE", "live")
    monkeypatch.setattr(ExperimentConfig, "CODEX_DOCKER_IMAGE", "fake-image")
    monkeypatch.chdir(tmp_path)

    hypothesis = "Persisted executor session hypothesis"
    experiment_id = "exp_persisted_executor_session"
    fingerprint = CodexExperimentAgent._fingerprint_hypothesis(hypothesis)
    artifact_scope_id = f"{experiment_id}__{fingerprint}"
    run_id = CodexExperimentAgent._build_run_id(experiment_id, fingerprint)
    current_stage = "stage1_basic_validation"
    session_index = 1
    container_name = CodexExperimentAgent._build_executor_stage_session_container_name(
        run_id=run_id,
        current_stage=current_stage,
        executor_session_index=session_index,
    )

    seed_runner = _SessionAwareReviewerRetryingMultiStageLoopDockerRunner(tmp_path)
    seed_agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=seed_runner,
    )
    seed_agent.project_root = tmp_path
    seed_agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    seed_agent.results_dir.mkdir(parents=True, exist_ok=True)

    preparation = seed_runner.preparation_delegate.prepare_role_execution(
        run_id=run_id,
        artifact_scope_id=artifact_scope_id,
        role="executor",
        project_root=tmp_path,
        executor_session_index=session_index,
        executor_attempt_index=1,
    )
    seed_agent._remember_executor_stage_session(
        run_id=run_id,
        current_stage=current_stage,
        session_payload={
            "container_name": container_name,
            "executor_session_index": session_index,
            "executor_attempt_index": 1,
            "preparation": preparation,
            "role_layout": preparation["role_layout"],
            "workspace_copy_dir": preparation["role_layout"].get(
                "workspace_copy_dir",
                "",
            ),
            "codex_home_dir": preparation["role_layout"].get("codex_home_dir", ""),
        },
    )

    active_executor_session_path = build_codex_shared_active_executor_session_path(
        run_id,
        project_root=tmp_path,
    )
    assert active_executor_session_path.exists()

    resume_runner = _SessionAwareReviewerRetryingMultiStageLoopDockerRunner(tmp_path)
    resume_runner._session_mount_plans[container_name] = dict(
        preparation["mount_plan"]
    )
    resume_agent = CodexExperimentAgent(
        cli_runner=CodexCliRunner(binary_parts=["codex"]),
        docker_runner=resume_runner,
    )
    resume_agent.project_root = tmp_path
    resume_agent.results_dir = tmp_path / "experiment_results" / "codex_runs"
    resume_agent.results_dir.mkdir(parents=True, exist_ok=True)

    result = resume_agent.run_stage_loop(
        hypothesis=hypothesis,
        domain="protein_structure",
        user_goal="Resume same-stage execution from persisted executor session state.",
        skip_execution=False,
        resume_from=experiment_id,
        start_stage=current_stage,
    )

    execution_stage = result["stages"]["execution"]
    assert resume_runner.executor_session_starts == []
    assert [item["container_name"] for item in resume_runner.executor_session_execs] == [
        container_name
    ]
    assert execution_stage["executor_session_reused"] is True
    assert execution_stage["executor_session_index"] == session_index
    assert execution_stage["executor_attempt_index"] == 2
    assert not active_executor_session_path.exists()


def test_stage_loop_transition_view_requires_host_transition_gate_for_auto_transition():
    view = CodexExperimentAgent._extract_stage_loop_transition_view(
        {
            "stage_snapshot": {
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_action": "complete_stage2_real_dataset_validation",
                "stage_transition_candidate": True,
            },
            "experiment_state": {
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_recommended_action": "complete_stage2_real_dataset_validation",
                "stage_transition_candidate": True,
            },
        }
    )

    assert view["host_transition_gate_available"] is False
    assert view["current_stage"] == "stage2_real_dataset_validation"
    assert view["next_stage"] == ""
    assert view["next_action"] == "complete_stage2_real_dataset_validation"
    assert view["transition_candidate"] is False
