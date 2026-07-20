from __future__ import annotations

import hashlib
import inspect
import json
import os
import re
import shutil
import sys
from datetime import datetime
from copy import deepcopy
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from agents.experiment_execution_input_builder import ExperimentExecutionInputBuilder
from agents.experiment_objective import ExperimentObjectiveAgent
from agents.implementation_fit_reviewer import (
    ImplementationFitReviewer,
    record_review_feedback_dispatch,
)
from agents.supervision_engine import SupervisionEngine
from core.artifact_validator import ArtifactValidator
from core.atomic_persistence import atomic_write_json, atomic_write_text
from core.ai4s_dataset_registry import (
    AI4S_DATASET_BROKEN_STATUS,
    AI4S_DATASET_INCOMPLETE_STATUS,
    AI4S_DATASET_NEEDS_REFRESH_STATUS,
    AI4S_DATASET_READY_STATUS,
    build_ai4s_dataset_catalog_path,
    build_ai4s_dataset_readme_path,
)
from core.codex_cli_runner import CodexCliRunner
from core.codex_docker_runner import CodexDockerRunner
from core.codex_reviewer_input_package import build_reviewer_input_package
from core.codex_role_layout import ensure_codex_role_layout
from core.codex_skill_pack_builder import CodexSkillPackBuilder
from core.codex_run_layout import (
    build_codex_executor_attempt_dir,
    build_codex_executor_local_output_schema_path,
    build_codex_executor_prompt_path,
    build_codex_executor_session_dir,
    build_codex_run_host_status_path,
    build_codex_run_summary_path,
    build_codex_runs_root,
    build_codex_shared_artifact_probe_initial_path,
    build_codex_shared_artifact_probe_latest_path,
    build_codex_shared_artifact_validation_summary_path,
    build_codex_shared_active_executor_session_path,
    build_codex_shared_active_host_run_path,
    build_codex_shared_experiment_materials_handoff_path,
    build_codex_shared_final_closure_path,
    build_codex_shared_materials_ledger_path,
    build_codex_shared_resume_policy_path,
    build_codex_shared_validation_design_review_path,
    build_codex_stage_context_path,
    build_codex_stage_executor_attempt_dir,
    build_codex_stage_executor_local_output_schema_path,
    build_codex_stage_executor_prompt_path,
    build_codex_stage_executor_workspace_copy_dir,
    build_codex_stage_handoff_path,
    build_codex_stage_record_path,
    build_codex_stage_reviewer_review_dir,
    build_codex_stage_reviewer_input_package_path,
    build_codex_stage_reviewer_local_output_schema_path,
    build_codex_stage_reviewer_prompt_path,
    build_codex_stage_transition_gate_snapshot_path,
    build_codex_workspace_manifest_path,
    build_codex_reviewer_input_package_path,
    build_codex_reviewer_local_output_schema_path,
    build_codex_reviewer_prompt_path,
    find_next_codex_executor_attempt_index,
    find_next_codex_executor_session_index,
    find_next_codex_reviewer_round_index,
    find_next_codex_stage_executor_attempt_index,
    find_next_codex_stage_reviewer_review_index,
)
from core.codex_schema_registry import (
    build_executor_output_schema_path,
    build_reviewer_output_schema_path,
    load_json_schema,
)
from core.codex_write_boundary import (
    allowed_persistent_write_roots,
    assert_persistent_write_path_allowed,
)
from core.experiment_artifact_contracts import build_artifact_scope_id
from core.experiment_control_contracts import (
    get_stage_artifact_repair_action,
    get_stage_complete_action,
    get_stage_continue_action,
    get_stage_targeted_action,
)
from core.experiment_materials import (
    build_experiment_materials_handoff,
    build_final_closure_from_materials_handoff,
    build_stage_material_record,
    load_stage_material_records,
)
from core.experiment_execution_package import (
    build_execution_input_package_mirror,
    extract_execution_input_package,
)
from core.experiment_spec import normalize_experiment_spec
from core.experiment_state_machine import ExperimentStateMachine
from core.experiment_state_summary import (
    build_host_experiment_state_from_execution_stage,
    extract_stage_phase_sequence_summary,
)
from core.experiment_validator_texts import build_stage_validator_script_text
from core.experiment_validation_design import (
    build_review_facets,
    build_runtime_fingerprint_scaffold,
    build_validation_design_review,
    normalize_runtime_fingerprint,
    summarize_validation_design_review,
)
from core.persisted_file_audit import (
    diff_allowed_tree_group_snapshots,
    snapshot_allowed_trees,
)
from core.settings import Config, ExperimentConfig
from core.stage1_dataset_slice import (
    build_stage1_dataset_access_policy,
    build_stage1_dataset_slice_plan,
)
from core.stage_progression_policy import get_default_stage_sequence
from core.stage_registry import EXPERIMENT_SUBSTAGE_ORDER, normalize_stage, to_experiment_entry_stage
from core.stage_runtime_config import build_stage_runtime_config


def _emit_stage_entry(stage_name: str, context: str = "") -> None:
    normalized_stage = str(stage_name or "").strip()
    if not normalized_stage:
        return
    detail = f" [{context}]" if str(context or "").strip() else ""
    print(f"[STAGE] Entering stage: {normalized_stage}{detail}")


class CodexExperimentAgent:
    """Experiment validation agent skeleton backed by Codex CLI + Docker.

    Current behavior:
    - prepare stage context and execution packaging
    - prepare workspace copy, role layout, and docker mount plan
    - render the Codex CLI command that would run inside the container
    - optionally execute through CodexDockerRunner
    - validate any produced final output through CodexCliRunner

    Current limitation:
    - the host may still force dry_run through config or per-run overrides
    - this skeleton does not yet implement the full host-supervised experiment loop
    """

    _EXECUTOR_SELF_REPAIR_MAX_ATTEMPTS = 2
    _EXECUTOR_SELF_REPAIR_LOG_CHAR_LIMIT = 6000
    _AUTO_DEPENDENCY_REPAIR_MAX_ATTEMPTS = 2
    _MISSING_DEPENDENCY_PATTERNS = (
        re.compile(r"ModuleNotFoundError:\s+No module named ['\"]([^'\"]+)['\"]"),
        re.compile(r"ImportError:\s+No module named ['\"]([^'\"]+)['\"]"),
    )
    _AUTO_DEPENDENCY_PACKAGE_MAP = {
        "bio": ["biopython"],
        "bs4": ["beautifulsoup4"],
        "cv2": ["opencv-python"],
        "dateutil": ["python-dateutil"],
        "faiss": ["faiss-cpu"],
        "google.protobuf": ["protobuf"],
        "pil": ["pillow"],
        "pydantic": ["pydantic"],
        "pydantic_core": ["pydantic-core"],
        "skimage": ["scikit-image"],
        "sklearn": ["scikit-learn"],
        "torch_geometric": ["torch-geometric"],
        "yaml": ["PyYAML"],
    }
    _AUTO_DEPENDENCY_LOCAL_MODULE_PREFIXES = {
        "agents",
        "core",
        "resources",
        "scripts",
        "tests",
        "tools",
        "workflows",
    }

    def __init__(
        self,
        *,
        cli_runner: CodexCliRunner | None = None,
        docker_runner: CodexDockerRunner | None = None,
    ) -> None:
        self.project_root = Path(__file__).resolve().parents[1]
        self.results_dir = self.project_root / "experiment_results" / "codex_runs"
        self.results_dir.mkdir(parents=True, exist_ok=True)
        self.objective_agent = ExperimentObjectiveAgent()
        self.execution_input_builder = ExperimentExecutionInputBuilder()
        self.input_builder = self.execution_input_builder
        self.cli_runner = cli_runner or CodexCliRunner(
            binary_parts=[ExperimentConfig.CODEX_CLI_BINARY]
        )
        self.docker_runner = docker_runner or CodexDockerRunner(
            binary_parts=[ExperimentConfig.CODEX_DOCKER_BINARY]
        )
        self._latest_run_status_path: Path | None = None
        self._executor_stage_sessions: dict[tuple[str, str], dict[str, Any]] = {}
        self._stage_loop_session_management_depth = 0
        self._active_host_run_lock_depths: dict[str, int] = {}

    def get_host_status_index_path(self) -> str:
        if isinstance(self._latest_run_status_path, Path) and self._latest_run_status_path.exists():
            return str(self._latest_run_status_path)
        latest_status_paths = sorted(
            self.results_dir.glob("*/host_run_status.json"),
            key=lambda path: path.stat().st_mtime if path.exists() else 0,
            reverse=True,
        )
        if latest_status_paths:
            return str(latest_status_paths[0])
        return str((self.results_dir / "missing_host_run_status.json").resolve())

    def run_stage_loop(
        self,
        hypothesis: str,
        domain: str = "protein_structure",
        user_goal: str = "",
        skip_execution: bool = False,
        approval_callback: Optional[Callable[[str], bool]] = None,
        resume_from: Optional[str] = None,
        start_stage: Optional[str] = None,
        sandbox_mode: str = "new",
        stage_policy: Optional[Dict[str, Any]] = None,
        follow_up_context: Optional[Dict[str, Any]] = None,
        benchmark_evidence_bundle: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not hasattr(self, "_stage_loop_session_management_depth"):
            self._stage_loop_session_management_depth = 0
        if not hasattr(self, "_executor_stage_sessions"):
            self._executor_stage_sessions = {}
        if not hasattr(self, "_active_host_run_lock_depths"):
            self._active_host_run_lock_depths = {}
        self._stage_loop_session_management_depth += 1
        stage_loop_run_id = ""
        try:
            loop_mode = self._resolve_stage_loop_mode(
                stage_policy=stage_policy,
                skip_execution=skip_execution,
            )
            max_iterations = self._resolve_stage_loop_max_iterations(stage_policy)
            normalized_stage_policy = (
                dict(stage_policy) if isinstance(stage_policy, dict) else {}
            )
            current_follow_up_context = (
                dict(follow_up_context) if isinstance(follow_up_context, dict) else {}
            )
            current_resume_from = resume_from
            current_start_stage = start_stage
            stage_loop_experiment_id = self._resolve_experiment_id(
                resume_from=current_resume_from,
                domain=domain,
            )
            stage_loop_run_id = self._build_run_id(
                stage_loop_experiment_id,
                self._fingerprint_hypothesis(hypothesis),
            )
            self._acquire_active_host_run_lock(
                run_id=stage_loop_run_id,
                current_stage=self._normalize_requested_stage(current_start_stage),
                loop_mode=loop_mode,
            )
            history: list[dict[str, Any]] = []
            visited_stages: list[str] = []
            stop_reason = "single_stage_mode"
            terminal_stage_ready = False
            latest_result: dict[str, Any] = {}
            active_hypothesis = str(hypothesis or "").strip()

            persisted_terminal_result = (
                self._maybe_resume_terminal_stage_loop_from_persisted_truth(
                    hypothesis=hypothesis,
                    domain=domain,
                    resume_from=current_resume_from,
                    start_stage=current_start_stage,
                    loop_mode=loop_mode,
                    max_iterations=max_iterations,
                    skip_execution=skip_execution,
                )
            )
            if persisted_terminal_result:
                return persisted_terminal_result

            for iteration in range(1, max_iterations + 1):
                self._refresh_active_host_run_lock(
                    run_id=stage_loop_run_id,
                    current_stage=self._normalize_requested_stage(current_start_stage),
                )
                _emit_stage_entry(
                    self._normalize_requested_stage(current_start_stage),
                    f"stage_loop iteration={iteration}",
                )
                stage_result = self.run_full_pipeline(
                    hypothesis=active_hypothesis,
                    domain=domain,
                    user_goal=user_goal,
                    skip_execution=skip_execution,
                    approval_callback=approval_callback,
                    resume_from=current_resume_from,
                    start_stage=current_start_stage,
                    sandbox_mode=sandbox_mode,
                    stage_policy=normalized_stage_policy,
                    follow_up_context=current_follow_up_context,
                    benchmark_evidence_bundle=benchmark_evidence_bundle,
                )
                latest_result = (
                    stage_result if isinstance(stage_result, dict) else {}
                )
                transition_view = self._extract_stage_loop_transition_view(latest_result)
                current_stage = transition_view["current_stage"]
                next_stage = transition_view["next_stage"]
                transition_candidate = transition_view["transition_candidate"]
                host_next_action = transition_view["next_action"]
                host_transition_gate_available = bool(
                    transition_view.get("host_transition_gate_available", False)
                )
                execution_stage = (
                    latest_result.get("stages", {}).get("execution", {})
                    if isinstance(latest_result.get("stages", {}), dict)
                    and isinstance(
                        latest_result.get("stages", {}).get("execution", {}),
                        dict,
                    )
                    else {}
                )
                current_run_id = str(execution_stage.get("run_id", "") or "").strip()
                if current_stage:
                    self._refresh_active_host_run_lock(
                        run_id=current_run_id or stage_loop_run_id,
                        current_stage=current_stage,
                    )
                visited_stages.append(current_stage or f"iteration_{iteration}")
                history.append(
                    {
                        "iteration": iteration,
                        "current_stage": current_stage,
                        "next_stage": next_stage,
                        "transition_candidate": transition_candidate,
                        "host_transition_gate_available": host_transition_gate_available,
                        "host_next_action": host_next_action,
                        "experiment_id": str(latest_result.get("experiment_id", "") or "").strip(),
                        "artifact_scope_id": str(latest_result.get("artifact_scope_id", "") or "").strip(),
                        "executor_session_index": int(
                            execution_stage.get("executor_session_index", 0) or 0
                        ),
                        "executor_attempt_index": int(
                            execution_stage.get("executor_attempt_index", 0) or 0
                        ),
                        "executor_session_reused": bool(
                            execution_stage.get("executor_session_reused", False)
                        ),
                    }
                )

                if (
                    loop_mode == "host_auto_transition"
                    and not skip_execution
                    and not host_transition_gate_available
                ):
                    stop_reason = "host_transition_gate_missing"
                    break

                if (
                    loop_mode == "host_auto_transition"
                    and not skip_execution
                    and self._should_continue_stage_loop_in_current_stage(
                        current_stage=current_stage,
                        next_stage=next_stage,
                        transition_candidate=transition_candidate,
                        host_next_action=host_next_action,
                        same_stage_repair_allowed=bool(
                            transition_view.get("same_stage_repair_allowed", True)
                        ),
                    )
                ):
                    stop_reason = "max_stage_iterations_reached"
                    current_resume_from = str(
                        latest_result.get("experiment_id", "") or current_resume_from or ""
                    ).strip() or current_resume_from
                    current_start_stage = current_stage or current_start_stage
                    current_follow_up_context = self._build_stage_loop_follow_up_context(
                        previous_follow_up_context=current_follow_up_context,
                        stage_result=latest_result,
                        next_stage=current_start_stage or current_stage,
                        source_stage=current_stage or "",
                    )
                    continue

                if self._stage_loop_view_is_terminal_completed_packaging(
                    transition_view
                ):
                    latest_result = self._commit_terminal_completed_packaging_if_ready(
                        latest_result
                    )
                    stop_reason = "terminal_stage_ready_for_completed_packaging"
                    terminal_stage_ready = True
                    break

                if (
                    loop_mode != "host_auto_transition"
                    or skip_execution
                    or not transition_candidate
                ):
                    stop_reason = (
                        "transition_candidate_not_ready"
                        if loop_mode == "host_auto_transition" and not transition_candidate
                        else stop_reason
                    )
                    break

                if not next_stage:
                    stop_reason = "next_stage_missing"
                    break
                if next_stage not in EXPERIMENT_SUBSTAGE_ORDER:
                    stop_reason = "next_stage_not_in_experiment_progression"
                    break
                if next_stage == current_stage or next_stage in visited_stages:
                    stop_reason = "stage_loop_cycle_detected"
                    break

                checkpoint_commit_required = (
                    self._host_transition_checkpoint_context_available(latest_result)
                )
                latest_result = self._commit_host_stage_transition_checkpoint_if_ready(
                    latest_result
                )
                committed_transition_view = self._extract_stage_loop_transition_view(
                    latest_result
                )
                if (
                    checkpoint_commit_required
                    and
                    str(committed_transition_view.get("current_stage", "") or "").strip()
                    != next_stage
                ):
                    stop_reason = "host_transition_checkpoint_not_committed"
                    break

                if current_run_id and current_stage:
                    self._cleanup_executor_stage_session(
                        run_id=current_run_id,
                        current_stage=current_stage,
                    )
                stop_reason = "max_stage_iterations_reached"
                active_hypothesis = self._resolve_next_stage_hypothesis(
                    stage_result=latest_result,
                    source_stage=current_stage,
                    fallback_hypothesis=active_hypothesis,
                )
                current_resume_from = str(
                    latest_result.get("experiment_id", "") or current_resume_from or ""
                ).strip() or current_resume_from
                current_start_stage = next_stage
                self._refresh_active_host_run_lock(
                    run_id=current_run_id or stage_loop_run_id,
                    current_stage=current_start_stage,
                )
                current_follow_up_context = self._build_stage_loop_follow_up_context(
                    previous_follow_up_context=current_follow_up_context,
                    stage_result=latest_result,
                    next_stage=next_stage,
                    source_stage=current_stage or "",
                )

            if isinstance(latest_result, dict):
                latest_result["stage_loop"] = {
                    "mode": loop_mode,
                    "max_iterations": max_iterations,
                    "history": history,
                    "stop_reason": stop_reason,
                    "terminal_stage_ready": terminal_stage_ready,
                    "visited_stages": visited_stages,
                }
                self._inject_stage_loop_context_into_result(
                    result=latest_result,
                    stage_loop_summary=latest_result["stage_loop"],
                )
                if terminal_stage_ready:
                    latest_result = self._attach_terminal_final_closure_if_ready(
                        latest_result
                    )
                execution_stage = (
                    latest_result.get("stages", {}).get("execution", {})
                    if isinstance(latest_result.get("stages", {}), dict)
                    and isinstance(latest_result.get("stages", {}).get("execution", {}), dict)
                    else {}
                )
                run_id = str(execution_stage.get("run_id", "") or "").strip()
                if run_id and isinstance(getattr(self, "project_root", None), Path):
                    self._persist_run_summary(run_id=run_id, results_payload=latest_result)
            return latest_result
        finally:
            if stage_loop_run_id:
                self._release_active_host_run_lock(run_id=stage_loop_run_id)
            self._stage_loop_session_management_depth = max(
                0,
                self._stage_loop_session_management_depth - 1,
            )
            if self._stage_loop_session_management_depth == 0:
                self._cleanup_all_executor_stage_sessions()

    def run_full_pipeline(
        self,
        hypothesis: str,
        domain: str = "protein_structure",
        user_goal: str = "",
        skip_execution: bool = False,
        approval_callback: Optional[Callable[[str], bool]] = None,
        resume_from: Optional[str] = None,
        start_stage: Optional[str] = None,
        sandbox_mode: str = "new",
        stage_policy: Optional[Dict[str, Any]] = None,
        follow_up_context: Optional[Dict[str, Any]] = None,
        benchmark_evidence_bundle: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        del approval_callback

        normalized_benchmark_evidence_bundle = (
            dict(benchmark_evidence_bundle)
            if isinstance(benchmark_evidence_bundle, dict)
            else {}
        )
        resolved_execution_mode = self._resolve_codex_execution_mode(
            stage_policy=stage_policy,
            follow_up_context=follow_up_context,
        )
        requested_sandbox = self._resolve_codex_sandbox(
            stage_policy=stage_policy,
            follow_up_context=follow_up_context,
        )
        resolved_sandbox = self._resolve_effective_codex_sandbox(
            requested_sandbox=requested_sandbox,
            execution_mode=resolved_execution_mode,
        )
        sandbox_resolution_reason = self._describe_codex_sandbox_resolution(
            requested_sandbox=requested_sandbox,
            resolved_sandbox=resolved_sandbox,
            execution_mode=resolved_execution_mode,
        )
        experiment_id = self._resolve_experiment_id(
            resume_from=resume_from,
            domain=domain,
        )
        requested_stage = self._normalize_requested_stage(start_stage)
        hypothesis_fingerprint = self._fingerprint_hypothesis(hypothesis)
        artifact_scope_id = build_artifact_scope_id(
            experiment_id,
            hypothesis_fingerprint,
        )
        run_id = self._build_run_id(experiment_id, hypothesis_fingerprint)
        resume_policy = self._build_resume_policy(
            experiment_id=experiment_id,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
            requested_stage=requested_stage,
            hypothesis=hypothesis,
            domain=domain,
            resume_from=resume_from,
            sandbox_mode=sandbox_mode,
            follow_up_context=follow_up_context,
        )
        reviewer_round_index = int(resume_policy["reviewer_round_index"])
        resume_context = {
            "resume_requested": bool(str(resume_from or "").strip()),
            "resume_from": str(resume_from or "").strip(),
            "requested_stage": requested_stage,
            "sandbox_mode": str(resume_policy.get("effective_sandbox_mode", "new") or "new"),
            "sandbox_decision_reason": str(
                resume_policy.get("strategy_reason", "") or ""
            ),
            "follow_up_context": (
                follow_up_context if isinstance(follow_up_context, dict) else {}
            ),
        }
        hypothesis = self._resolve_effective_stage_hypothesis(
            hypothesis=hypothesis,
            requested_stage=requested_stage,
            run_id=run_id,
            follow_up_context=follow_up_context,
        )
        objective_context = self.objective_agent.infer_objective(
            user_goal=user_goal,
            hypothesis=hypothesis,
            domain=domain,
            sota_context=normalized_benchmark_evidence_bundle,
        )
        input_package = self.execution_input_builder.build_input_package(
            hypothesis=hypothesis,
            domain=domain,
            user_goal=user_goal,
            objective_context=objective_context,
            current_stage=requested_stage,
            artifact_scope_id=artifact_scope_id,
            resume_context=resume_context,
            follow_up_context=follow_up_context,
        )
        input_package = normalize_experiment_spec(
            input_package,
            fallback={
                "hypothesis": hypothesis,
                "domain": domain,
                "user_goal": user_goal,
                "current_stage": requested_stage,
                "artifact_scope_id": artifact_scope_id,
                "requirements": [],
                "constraints": [],
                "dataset_policy": ExperimentConfig.EXPERIMENT_DATASET_POLICY,
                "gpu_mode": ExperimentConfig.EXPERIMENT_GPU_MODE,
                "resume_context": resume_context,
                "paper_entry_policy": ExperimentConfig.EXPERIMENT_PAPER_ENTRY_POLICY,
            },
        )
        resolved_gpu_mode = self._normalize_gpu_mode(
            input_package.get("gpu_mode", ExperimentConfig.EXPERIMENT_GPU_MODE)
        )
        dry_run = bool(skip_execution or resolved_execution_mode != "live")
        normalized_resume_context = (
            dict(input_package.get("resume_context", {}))
            if isinstance(input_package.get("resume_context", {}), dict)
            else dict(resume_context)
        )
        stage_runtime_config = build_stage_runtime_config(
            requested_stage,
            artifact_scope_id=artifact_scope_id,
        )
        validation_design_review = build_validation_design_review(
            current_stage=requested_stage,
            hypothesis=hypothesis,
            domain=domain,
            user_goal=user_goal,
            objective_context=objective_context,
            stage_runtime_config=stage_runtime_config,
            input_package=input_package,
        )
        shared_validation_design_review_path = (
            build_codex_shared_validation_design_review_path(
                run_id,
                project_root=self.project_root,
            )
        )
        current_stage_context = self._build_current_stage_context(
            run_id=run_id,
            experiment_id=experiment_id,
            hypothesis=hypothesis,
            domain=domain,
            user_goal=user_goal,
            artifact_scope_id=artifact_scope_id,
            current_stage=requested_stage,
            objective_context=objective_context,
            resume_context=normalized_resume_context,
            resume_policy=resume_policy,
            resolved_execution_mode=resolved_execution_mode,
            requested_sandbox=requested_sandbox,
            resolved_sandbox=resolved_sandbox,
            sandbox_resolution_reason=sandbox_resolution_reason,
            gpu_mode=resolved_gpu_mode,
            stage_policy=stage_policy,
            stage_runtime_config=stage_runtime_config,
            validation_design_review=validation_design_review,
            validation_design_review_path=str(shared_validation_design_review_path),
        )
        prior_stage_summary = self._extract_prior_stage_summary(follow_up_context)
        write_roots = allowed_persistent_write_roots(
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
            project_root=self.project_root,
        )
        required_artifact_keys = tuple(
            str(item).strip()
            for item in stage_runtime_config.get("artifact_schema", {}).get(
                "required_artifact_keys",
                (),
            )
            if str(item).strip()
        )
        initial_artifact_probe = ArtifactValidator.normalize_artifact_probe_payload(
            ArtifactValidator.build_empty_artifact_probe(
                required_artifacts=required_artifact_keys,
            )
        )
        session_support_enabled = bool(
            not dry_run and self._docker_runner_supports_executor_stage_sessions()
        )
        active_executor_stage_session = (
            self._get_executor_stage_session(
                run_id=run_id,
                current_stage=requested_stage,
            )
            if session_support_enabled
            else {}
        )
        executor_session_reused = bool(active_executor_stage_session)
        executor_session_index = int(
            (
                active_executor_stage_session.get(
                    "executor_session_index",
                    resume_policy.get("executor_session_index", 1),
                )
                if executor_session_reused
                else resume_policy.get("executor_session_index", 1)
            )
            or 1
        )
        executor_attempt_index = int(
            (
                max(
                    find_next_codex_stage_executor_attempt_index(
                        run_id,
                        requested_stage,
                        project_root=self.project_root,
                    ),
                    find_next_codex_executor_attempt_index(
                        run_id,
                        executor_session_index,
                        project_root=self.project_root,
                    ),
                    int(
                        active_executor_stage_session.get("executor_attempt_index", 0) or 0
                    )
                    + 1
                    if executor_session_reused
                    else 1,
                )
                if executor_session_reused
                else resume_policy.get("executor_attempt_index", 1)
            )
            or 1
        )
        if executor_session_reused:
            preparation = dict(active_executor_stage_session.get("preparation", {}))
            session_layout = dict(active_executor_stage_session.get("role_layout", {}))
            executor_layout = ensure_codex_role_layout(
                run_id=run_id,
                role="executor",
                stage_name=requested_stage,
                project_root=self.project_root,
                executor_session_index=executor_session_index,
                executor_attempt_index=executor_attempt_index,
            )
        else:
            preparation = self.docker_runner.prepare_role_execution(
                run_id=run_id,
                artifact_scope_id=artifact_scope_id,
                role="executor",
                stage_name=requested_stage,
                project_root=self.project_root,
                executor_session_index=executor_session_index,
                executor_attempt_index=executor_attempt_index,
            )
            session_layout = dict(preparation["role_layout"])
            executor_layout = dict(session_layout)
        executor_root_dir = Path(executor_layout["root_dir"])
        executor_codex_home_dir = Path(session_layout["codex_home_dir"])
        output_dir = Path(executor_layout["output_dir"])
        logs_dir = Path(executor_layout["logs_dir"])
        host_prompt_path = build_codex_executor_prompt_path(
            run_id,
            executor_session_index,
            executor_attempt_index=executor_attempt_index,
            project_root=self.project_root,
        )
        host_prompt_path = build_codex_stage_executor_prompt_path(
            run_id,
            requested_stage,
            attempt_index=executor_attempt_index,
            project_root=self.project_root,
        )
        host_schema_path = build_codex_executor_local_output_schema_path(
            run_id,
            executor_session_index,
            executor_attempt_index=executor_attempt_index,
            project_root=self.project_root,
        )
        host_schema_path = build_codex_stage_executor_local_output_schema_path(
            run_id,
            requested_stage,
            attempt_index=executor_attempt_index,
            project_root=self.project_root,
        )
        host_final_output_path = output_dir / "final_message.json"
        host_parsed_output_path = output_dir / "parsed_output.json"
        host_stdout_path = logs_dir / "stdout.txt"
        host_events_path = logs_dir / "events.jsonl"
        host_stderr_path = logs_dir / "stderr.txt"
        stage_context_path = build_codex_stage_context_path(
            run_id,
            requested_stage,
            project_root=self.project_root,
        )
        stage_handoff_path = build_codex_stage_handoff_path(
            run_id,
            requested_stage,
            project_root=self.project_root,
        )
        stage_record_path = build_codex_stage_record_path(
            run_id,
            requested_stage,
            project_root=self.project_root,
        )
        transition_gate_snapshot_path = build_codex_stage_transition_gate_snapshot_path(
            run_id,
            requested_stage,
            project_root=self.project_root,
        )
        stage_dir = stage_context_path.parent
        executor_brief_path = stage_dir / "executor_brief.json"
        dataset_access_policy_path = stage_dir / "dataset_access_policy.json"
        stage1_dataset_slice_plan_path = stage_dir / "stage1_dataset_slice_plan.json"
        shared_materials_ledger_path = build_codex_shared_materials_ledger_path(
            run_id,
            project_root=self.project_root,
        )
        shared_materials_handoff_path = (
            build_codex_shared_experiment_materials_handoff_path(
                run_id,
                project_root=self.project_root,
            )
        )
        shared_final_closure_path = build_codex_shared_final_closure_path(
            run_id,
            project_root=self.project_root,
        )
        shared_resume_policy_path = build_codex_shared_resume_policy_path(
            run_id,
            project_root=self.project_root,
        )
        shared_artifact_probe_initial_path = build_codex_shared_artifact_probe_initial_path(
            run_id,
            project_root=self.project_root,
        )
        shared_artifact_probe_latest_path = build_codex_shared_artifact_probe_latest_path(
            run_id,
            project_root=self.project_root,
        )
        shared_artifact_validation_summary_path = (
            build_codex_shared_artifact_validation_summary_path(
                run_id,
                project_root=self.project_root,
            )
        )
        workspace_manifest_path = build_codex_workspace_manifest_path(
            run_id,
            project_root=self.project_root,
        )
        skill_pack_builder = CodexSkillPackBuilder(project_root=self.project_root)
        executor_skill_pack = skill_pack_builder.build_executor_skill_pack(
            session_layout["skill_instance_dir"],
            current_stage_context=current_stage_context,
            input_package=input_package,
            prior_stage_summary=prior_stage_summary,
            benchmark_evidence_bundle=normalized_benchmark_evidence_bundle,
        )
        executor_reference_payloads = (
            executor_skill_pack.get("reference_payloads", {})
            if isinstance(executor_skill_pack.get("reference_payloads", {}), dict)
            else {}
        )
        resolved_model_config = Config.resolve_model_config()
        container_current_stage_context_path = (
            self.docker_runner.host_path_to_container_path(
                stage_context_path,
                project_root=self.project_root,
            )
        )
        container_stage_handoff_path = self.docker_runner.host_path_to_container_path(
            stage_handoff_path,
            project_root=self.project_root,
        )
        container_codex_home_prompt_path = self.docker_runner.host_path_to_container_path(
            executor_codex_home_dir,
            project_root=self.project_root,
        )

        self._copy_schema_to_run_path(
            source_path=build_executor_output_schema_path(project_root=self.project_root),
            destination_path=host_schema_path,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_text(
            host_prompt_path,
            self._build_executor_prompt(
                current_stage_context=current_stage_context,
                required_artifact_keys=required_artifact_keys,
                container_codex_home_path=container_codex_home_prompt_path,
                current_stage_context_path=container_current_stage_context_path,
                stage_handoff_path=container_stage_handoff_path,
            ),
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_json(
            stage_context_path,
            {
                **(
                    executor_reference_payloads.get("stage_context", {})
                    if isinstance(
                        executor_reference_payloads.get("stage_context", {}),
                        dict,
                    )
                    else {}
                ),
                "stage_record_json": str(stage_record_path),
                "transition_gate_snapshot_json": str(transition_gate_snapshot_path),
                "executor_brief_json": str(executor_brief_path),
                "dataset_access_policy_json": str(dataset_access_policy_path),
                "stage1_dataset_slice_plan_json": str(stage1_dataset_slice_plan_path),
            },
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_json(
            executor_brief_path,
            (
                executor_reference_payloads.get("executor_brief", {})
                if isinstance(
                    executor_reference_payloads.get("executor_brief", {}),
                    dict,
                )
                else {}
            ),
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_json(
            dataset_access_policy_path,
            (
                executor_reference_payloads.get("dataset_access_policy", {})
                if isinstance(
                    executor_reference_payloads.get("dataset_access_policy", {}),
                    dict,
                )
                else {}
            ),
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_json(
            stage1_dataset_slice_plan_path,
            (
                executor_reference_payloads.get("stage1_dataset_slice_plan", {})
                if isinstance(
                    executor_reference_payloads.get("stage1_dataset_slice_plan", {}),
                    dict,
                )
                else {}
            ),
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_json(
            stage_handoff_path,
            {
                "prior_stage_summary": prior_stage_summary,
                "requested_stage": requested_stage,
                "carried_generated_dirs": (
                    follow_up_context.get("carried_generated_dirs", [])
                    if isinstance(follow_up_context, dict)
                    and isinstance(follow_up_context.get("carried_generated_dirs", []), list)
                    else []
                ),
            },
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_json(
            shared_resume_policy_path,
            resume_policy,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_json(
            shared_validation_design_review_path,
            validation_design_review,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._preseed_stage1_validator_template_if_missing(
            current_stage=requested_stage,
            stage_runtime_config=stage_runtime_config,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        runtime_fingerprint_host_path = (
            self._preseed_runtime_fingerprint_scaffold_if_missing(
                current_stage=requested_stage,
                stage_runtime_config=stage_runtime_config,
                run_id=run_id,
                artifact_scope_id=artifact_scope_id,
            )
        )
        if runtime_fingerprint_host_path:
            current_stage_context["runtime_fingerprint_json"] = runtime_fingerprint_host_path
        self._persist_run_json(
            shared_artifact_probe_initial_path,
            initial_artifact_probe,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_text(
            executor_codex_home_dir / "config.toml",
            self._build_run_local_codex_config_toml(resolved_model_config),
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_json(
            executor_codex_home_dir / "auth.json",
            self._build_run_local_codex_auth_payload(resolved_model_config),
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )

        before_persistent_snapshot = snapshot_allowed_trees(write_roots)

        container_schema_path = self.docker_runner.host_path_to_container_path(
            host_schema_path,
            project_root=self.project_root,
        )
        container_final_output_path = self.docker_runner.host_path_to_container_path(
            host_final_output_path,
            project_root=self.project_root,
        )
        cli_command = self.cli_runner.build_exec_command(
            working_dir="/workspace/project",
            output_schema_path=container_schema_path,
            final_output_path=container_final_output_path,
            sandbox=resolved_sandbox,
            ask_for_approval=ExperimentConfig.CODEX_ASK_FOR_APPROVAL,
            model=resolved_model_config.get("model", ""),
            emit_json_events=True,
        )
        cli_plan_command = self._build_host_visible_cli_plan_command(
            cli_command,
            getattr(self.cli_runner, "binary_parts", []),
        )
        container_entrypoint = "/usr/local/bin/codex"
        container_inner_command = self._build_container_exec_args(cli_command)
        container_codex_home_path = self.docker_runner.host_path_to_container_path(
            executor_codex_home_dir,
            project_root=self.project_root,
        )
        observable_container_mode = self._resolve_observable_container_mode(
            stage_policy=stage_policy,
            follow_up_context=follow_up_context,
        )
        observable_container_name = self._build_observable_container_name(
            role="executor",
            run_id=run_id,
            ordinal=executor_attempt_index,
        )
        container_env = self._build_codex_container_env(
            resolved_model_config,
            container_codex_home_path=container_codex_home_path,
        )
        container_extra_args = self._build_codex_container_extra_args(
            container_entrypoint=container_entrypoint,
            gpu_mode=resolved_gpu_mode,
        )
        executor_session_container_name = str(
            active_executor_stage_session.get("container_name", "")
            if executor_session_reused
            else self._build_executor_stage_session_container_name(
                run_id=run_id,
                current_stage=requested_stage,
                executor_session_index=executor_session_index,
            )
        ).strip()
        docker_result: dict[str, Any] | None = None
        adopted_executor_attempt = self._maybe_adopt_completed_executor_attempt_for_resume(
            run_id=run_id,
            current_stage=requested_stage,
            resume_policy=resume_policy,
            current_executor_session_index=executor_session_index,
            current_executor_attempt_index=executor_attempt_index,
            follow_up_context=follow_up_context,
            output_schema_path=host_schema_path,
            destination_final_output_path=host_final_output_path,
            destination_parsed_output_path=host_parsed_output_path,
            destination_stdout_path=host_stdout_path,
            destination_stderr_path=host_stderr_path,
            destination_events_path=host_events_path,
        )
        if adopted_executor_attempt:
            docker_result = dict(adopted_executor_attempt.get("docker_result", {}))
            adopted_source_session_index = int(
                adopted_executor_attempt.get("source_executor_session_index", 0) or 0
            )
            adopted_source_attempt_index = int(
                adopted_executor_attempt.get("source_executor_attempt_index", 0) or 0
            )
            if adopted_source_session_index > 0 and adopted_source_attempt_index > 0:
                resume_policy["adopted_completed_executor_attempt"] = {
                    "executor_session_index": adopted_source_session_index,
                    "executor_attempt_index": adopted_source_attempt_index,
                }
                host_state_reuse = (
                    resume_policy.get("host_state_reuse", {})
                    if isinstance(resume_policy.get("host_state_reuse", {}), dict)
                    else {}
                )
                host_state_reuse["executor_logs"] = True
                host_state_reuse["executor_output"] = True
                resume_policy["host_state_reuse"] = host_state_reuse
        if session_support_enabled:
            if not isinstance(docker_result, dict):
                session_mount_plan = dict(preparation["mount_plan"])
                session_mount_plan["stage_name"] = requested_stage
                session_mount_plan["executor_session_index"] = executor_session_index
                session_mount_plan["executor_attempt_index"] = executor_attempt_index
                if not executor_session_reused:
                    session_start_result = self.docker_runner.start_session_container(
                        image=ExperimentConfig.CODEX_DOCKER_IMAGE,
                        mount_plan=session_mount_plan,
                        container_name=executor_session_container_name,
                        workdir="/workspace/project",
                        env=container_env,
                        extra_args=self._build_executor_session_container_extra_args(
                            gpu_mode=resolved_gpu_mode,
                        ),
                    )
                    if str(
                        session_start_result.get("execution_status", "") or ""
                    ).strip() == "started":
                        self._remember_executor_stage_session(
                            run_id=run_id,
                            current_stage=requested_stage,
                            session_payload={
                                "container_name": executor_session_container_name,
                                "executor_session_index": executor_session_index,
                                "executor_attempt_index": executor_attempt_index,
                                "status": "active",
                                "current_stage_generated_dir": str(
                                    stage_runtime_config.get("artifact_schema", {}).get(
                                        "stage_generated_dir",
                                        "",
                                    )
                                    or ""
                                ).strip(),
                                "carried_generated_dirs": [
                                    str(item).strip()
                                    for item in (
                                        follow_up_context.get("carried_generated_dirs", [])
                                        if isinstance(follow_up_context, dict)
                                        and isinstance(
                                            follow_up_context.get("carried_generated_dirs", []),
                                            list,
                                        )
                                        else []
                                    )
                                    if str(item).strip()
                                ],
                                "preparation": preparation,
                                "role_layout": session_layout,
                                "workspace_copy_dir": session_layout.get(
                                    "workspace_copy_dir",
                                    "",
                                ),
                                "codex_home_dir": session_layout.get(
                                    "codex_home_dir",
                                    "",
                                ),
                            },
                        )
                    else:
                        docker_result = dict(session_start_result)
                if not isinstance(docker_result, dict):
                    docker_result = self.docker_runner.run_command_in_session(
                        container_name=executor_session_container_name,
                        inner_command=[container_entrypoint, *container_inner_command],
                        timeout_seconds=ExperimentConfig.CODEX_DOCKER_TIMEOUT_SECONDS,
                        stdin_text=host_prompt_path.read_text(encoding="utf-8"),
                        stdout_path=host_stdout_path,
                        stderr_path=host_stderr_path,
                        preserve_container_on_timeout=True,
                    )
                    docker_result["image"] = str(
                        ExperimentConfig.CODEX_DOCKER_IMAGE or ""
                    ).strip()
                if str(docker_result.get("execution_status", "") or "").strip() == "timeout":
                    if not bool(
                        docker_result.get("session_container_preserved_on_timeout", False)
                    ):
                        self._cleanup_executor_stage_session(
                            run_id=run_id,
                            current_stage=requested_stage,
                        )
        else:
            if not isinstance(docker_result, dict):
                docker_run_kwargs: dict[str, Any] = {
                    "image": ExperimentConfig.CODEX_DOCKER_IMAGE,
                    "mount_plan": preparation["mount_plan"],
                    "inner_command": container_inner_command,
                    "timeout_seconds": ExperimentConfig.CODEX_DOCKER_TIMEOUT_SECONDS,
                    "stdin_text": host_prompt_path.read_text(encoding="utf-8"),
                    "stdout_path": host_stdout_path,
                    "stderr_path": host_stderr_path,
                    "remove_container": not observable_container_mode,
                    "env": container_env,
                    "extra_args": container_extra_args,
                    "dry_run": dry_run,
                }
                if observable_container_mode and self._docker_runner_accepts_kwarg(
                    "container_name"
                ):
                    docker_run_kwargs["container_name"] = observable_container_name
                docker_result = self.docker_runner.run_container(
                    **docker_run_kwargs,
                )
        docker_result = dict(docker_result) if isinstance(docker_result, dict) else {}
        executor_runtime_repair = {
            "attempted": False,
            "completed": False,
            "events": [],
        }
        if not adopted_executor_attempt:
            docker_result, executor_runtime_repair = (
                self._maybe_retry_failed_executor_in_session(
                    run_id=run_id,
                    artifact_scope_id=artifact_scope_id,
                    current_stage=requested_stage,
                    executor_session_container_name=executor_session_container_name,
                    session_support_enabled=session_support_enabled,
                    docker_result=docker_result,
                    host_prompt_path=host_prompt_path,
                    host_final_output_path=host_final_output_path,
                    host_parsed_output_path=host_parsed_output_path,
                    host_stdout_path=host_stdout_path,
                    host_stderr_path=host_stderr_path,
                    logs_dir=logs_dir,
                    container_entrypoint=container_entrypoint,
                    container_inner_command=container_inner_command,
                )
            )
        dependency_auto_repair = {
            "attempted": False,
            "completed": False,
            "events": [],
            "package_changes": [],
        }
        if not adopted_executor_attempt:
            docker_result, dependency_auto_repair = (
                self._maybe_auto_repair_missing_dependency_in_executor_session(
                    run_id=run_id,
                    artifact_scope_id=artifact_scope_id,
                    current_stage=requested_stage,
                    executor_session_container_name=executor_session_container_name,
                    session_support_enabled=session_support_enabled,
                    docker_result=docker_result,
                    host_prompt_path=host_prompt_path,
                    host_final_output_path=host_final_output_path,
                    host_parsed_output_path=host_parsed_output_path,
                    host_stdout_path=host_stdout_path,
                    host_stderr_path=host_stderr_path,
                    logs_dir=logs_dir,
                    container_entrypoint=container_entrypoint,
                    container_inner_command=container_inner_command,
                )
            )
        if host_stdout_path.exists():
            self._persist_run_text(
                host_events_path,
                host_stdout_path.read_text(encoding="utf-8"),
                run_id=run_id,
                artifact_scope_id=artifact_scope_id,
            )

        cli_validation = {
            "schema_valid": False,
            "validation_error": "",
            "final_output_present": False,
            "execution_status": "dry_run" if dry_run else "pending",
        }
        if not dry_run:
            cli_validation = self.cli_runner.validate_existing_output(
                output_schema_path=host_schema_path,
                final_output_path=host_final_output_path,
                parsed_output_path=host_parsed_output_path,
            )
        executor_output_payload = self._load_json_file(host_parsed_output_path)
        executor_reported_artifact_paths = self._extract_executor_reported_artifact_paths(
            executor_output_payload=executor_output_payload,
        )
        artifact_layout = self._build_artifact_layout(
            current_stage=requested_stage,
            artifact_scope_id=artifact_scope_id,
            stage_runtime_config=stage_runtime_config,
            executor_reported_artifact_paths=executor_reported_artifact_paths,
        )
        self._append_dependency_package_changes_to_run_manifests(
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
            artifact_layout=artifact_layout,
            dependency_auto_repair=dependency_auto_repair,
        )
        host_artifact_paths = self._resolve_host_artifact_paths(
            artifact_layout["canonical_container_paths"]
        )
        latest_artifact_probe = self._build_artifact_probe(
            host_artifact_paths=host_artifact_paths,
            required_artifact_keys=required_artifact_keys,
            current_stage=requested_stage,
        )
        latest_artifact_probe["stage_name"] = requested_stage
        latest_artifact_probe["artifact_scope_id"] = artifact_scope_id
        latest_artifact_probe["canonical_artifact_paths"] = dict(
            artifact_layout["canonical_container_paths"]
        )
        latest_artifact_probe["stage_local_artifact_paths"] = dict(
            artifact_layout["stage_local_container_paths"]
        )
        latest_artifact_probe["validation_report_path"] = str(
            artifact_layout["validation_report_container_path"]
        )
        artifact_probe_summary = ArtifactValidator.summarize_artifact_probe(
            latest_artifact_probe,
            include_parsed=True,
        )
        artifact_validation = ArtifactValidator.build_artifact_validation_summary(
            host_artifact_paths,
            current_stage=requested_stage,
        )
        cli_validation, executor_output_payload = self._maybe_synthesize_executor_output_from_ready_artifacts(
            current_stage=requested_stage,
            artifact_scope_id=artifact_scope_id,
            docker_result=docker_result,
            cli_validation=cli_validation,
            artifact_validation=artifact_validation,
            artifact_layout=artifact_layout,
            host_artifact_paths=host_artifact_paths,
            host_final_output_path=host_final_output_path,
            host_parsed_output_path=host_parsed_output_path,
            host_schema_path=host_schema_path,
            run_id=run_id,
        )
        executor_reported_artifact_paths = self._extract_executor_reported_artifact_paths(
            executor_output_payload=executor_output_payload,
        )
        if (
            isinstance(executor_output_payload, dict)
            and isinstance(executor_output_payload.get("commands_run", []), list)
            and isinstance(dependency_auto_repair.get("package_changes", []), list)
        ):
            executor_output_payload["commands_run"] = list(
                dict.fromkeys(
                    [
                        *[
                            str(item).strip()
                            for item in dependency_auto_repair.get("package_changes", [])
                            if str(item).strip()
                        ],
                        *[
                            str(item).strip()
                            for item in executor_output_payload.get("commands_run", [])
                            if str(item).strip()
                        ],
                    ]
                )
            )
        artifact_layout["executor_reported_artifact_paths"] = dict(
            executor_reported_artifact_paths
        )
        artifact_validation = self._annotate_artifact_validation_summary(
            artifact_validation,
            requested_stage=requested_stage,
            artifact_scope_id=artifact_scope_id,
            artifact_layout=artifact_layout,
        )
        runtime_fingerprint = self._normalize_runtime_fingerprint_for_execution(
            current_stage=requested_stage,
            stage_runtime_config=stage_runtime_config,
            artifact_scope_id=artifact_scope_id,
            run_id=run_id,
            executor_output_payload=executor_output_payload,
            artifact_layout=artifact_layout,
            host_artifact_paths=host_artifact_paths,
        )
        if runtime_fingerprint:
            current_stage_context["runtime_fingerprint"] = deepcopy(runtime_fingerprint)
            current_stage_context["runtime_fingerprint_verification_status"] = str(
                runtime_fingerprint.get("verification_status", "") or ""
            ).strip()
        self._persist_run_json(
            shared_artifact_probe_latest_path,
            latest_artifact_probe,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_json(
            shared_artifact_validation_summary_path,
            artifact_validation,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )

        reviewer_preparation = self.docker_runner.prepare_role_execution(
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
            role="reviewer",
            stage_name=requested_stage,
            project_root=self.project_root,
            reviewer_round_index=reviewer_round_index,
        )
        reviewer_layout = reviewer_preparation["role_layout"]
        reviewer_root_dir = Path(reviewer_layout["root_dir"])
        reviewer_codex_home_dir = Path(reviewer_layout["codex_home_dir"])
        reviewer_output_dir = Path(reviewer_layout["output_dir"])
        reviewer_logs_dir = Path(reviewer_layout["logs_dir"])
        reviewer_input_package_path = build_codex_reviewer_input_package_path(
            run_id,
            reviewer_round_index,
            project_root=self.project_root,
        )
        reviewer_input_package_path = build_codex_stage_reviewer_input_package_path(
            run_id,
            requested_stage,
            reviewer_round_index,
            project_root=self.project_root,
        )
        reviewer_prompt_path = build_codex_reviewer_prompt_path(
            run_id,
            reviewer_round_index,
            project_root=self.project_root,
        )
        reviewer_prompt_path = build_codex_stage_reviewer_prompt_path(
            run_id,
            requested_stage,
            reviewer_round_index,
            project_root=self.project_root,
        )
        reviewer_schema_copy_path = build_codex_reviewer_local_output_schema_path(
            run_id,
            reviewer_round_index,
            project_root=self.project_root,
        )
        reviewer_schema_copy_path = build_codex_stage_reviewer_local_output_schema_path(
            run_id,
            requested_stage,
            reviewer_round_index,
            project_root=self.project_root,
        )
        reviewer_final_output_path = reviewer_output_dir / "final_message.json"
        reviewer_parsed_output_path = reviewer_output_dir / "parsed_output.json"
        reviewer_stdout_path = reviewer_logs_dir / "stdout.txt"
        reviewer_events_path = reviewer_logs_dir / "events.jsonl"
        reviewer_stderr_path = reviewer_logs_dir / "stderr.txt"
        self._copy_schema_to_run_path(
            source_path=build_reviewer_output_schema_path(project_root=self.project_root),
            destination_path=reviewer_schema_copy_path,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        run_manifest_payload = self._load_json_file(
            host_artifact_paths.get("run_manifest_json", "")
        )
        reviewer_input_package = build_reviewer_input_package(
            run_id=run_id,
            review_round=reviewer_round_index,
            current_stage=requested_stage,
            artifact_scope_id=artifact_scope_id,
            hypothesis=hypothesis,
            objective_summary=self._extract_objective_summary(
                objective_context,
                user_goal=user_goal,
            ),
            run_manifest_payload=run_manifest_payload,
            canonical_artifact_paths=artifact_layout["canonical_container_paths"],
            artifact_validation_summary=artifact_validation,
            artifact_probe_summary=artifact_probe_summary,
            validation_design_review=current_stage_context.get(
                "validation_design_review", {}
            ),
            runtime_fingerprint=runtime_fingerprint,
            executor_summary=self._extract_executor_summary(
                executor_output_payload=executor_output_payload,
                cli_validation=cli_validation,
                dry_run=dry_run,
                skip_execution=skip_execution,
            ),
            commands_run_summary=executor_output_payload.get("commands_run", []),
            selected_log_excerpts=self._collect_log_excerpts(
                host_stdout_path,
                host_stderr_path,
            ),
        )
        reviewer_skill_pack = skill_pack_builder.build_reviewer_skill_pack(
            reviewer_layout["skill_instance_dir"],
            reviewer_input_package=reviewer_input_package,
            current_stage_context=current_stage_context,
            artifact_validation_summary=artifact_validation,
        )
        self._persist_run_json(
            reviewer_input_package_path,
            reviewer_input_package,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        reviewer_container_codex_home_prompt_path = self.docker_runner.host_path_to_container_path(
            reviewer_codex_home_dir,
            project_root=self.project_root,
        )
        reviewer_container_input_package_path = self.docker_runner.host_path_to_container_path(
            reviewer_input_package_path,
            project_root=self.project_root,
        )
        self._persist_run_text(
            reviewer_prompt_path,
            self._build_reviewer_prompt(
                reviewer_input_package,
                container_codex_home_path=reviewer_container_codex_home_prompt_path,
                reviewer_input_package_path=reviewer_container_input_package_path,
                current_stage_context_path=container_current_stage_context_path,
            ),
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_text(
            reviewer_codex_home_dir / "config.toml",
            self._build_run_local_codex_config_toml(resolved_model_config),
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_json(
            reviewer_codex_home_dir / "auth.json",
            self._build_run_local_codex_auth_payload(resolved_model_config),
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_json(
            workspace_manifest_path,
            preparation["workspace_manifest"],
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )

        reviewer_should_run = bool(
            not skip_execution
            and not dry_run
            and bool(cli_validation.get("schema_valid", False))
        )
        review_round_limit = max(
            1,
            int(reviewer_input_package.get("review_round_limit", 0) or 1),
        )
        review_budget_remaining = max(
            0,
            int(reviewer_input_package.get("review_budget", 0) or 0),
        )
        adopted_executor_requires_review = (
            bool(adopted_executor_attempt)
            and str(resume_policy.get("host_reviewer_status", "") or "").strip().lower()
            in {"", "pending", "skipped", "skeleton_prepared"}
        )
        reviewer_budget_exhausted = (
            reviewer_round_index > review_round_limit or review_budget_remaining <= 0
        )
        if reviewer_budget_exhausted and not adopted_executor_requires_review:
            reviewer_should_run = False
        reviewer_cli_validation = {
            "schema_valid": False,
            "validation_error": "",
            "final_output_present": False,
            "execution_status": "skipped",
        }
        reviewer_docker_result = {
            "schema_version": "codex_docker_runner_result_v1",
            "command": [],
            "image": str(ExperimentConfig.CODEX_DOCKER_IMAGE or "").strip(),
            "container_name": "",
            "exit_code": None,
            "timed_out": False,
            "execution_status": "skipped",
            "stdout_path": str(reviewer_stdout_path),
            "stderr_path": str(reviewer_stderr_path),
            "stderr_warnings_path": "",
            "stderr_warning_count": 0,
            "nonfatal_warnings": [],
        }
        reviewer_output_payload: dict[str, Any] = {}
        reviewer_status = "skeleton_prepared"
        reviewer_verdict = ""
        if not reviewer_should_run and reviewer_budget_exhausted:
            reviewer_status = "budget_exhausted"
        if reviewer_should_run:
            reviewer_container_schema_path = self.docker_runner.host_path_to_container_path(
                reviewer_schema_copy_path,
                project_root=self.project_root,
            )
            reviewer_container_final_output_path = self.docker_runner.host_path_to_container_path(
                reviewer_final_output_path,
                project_root=self.project_root,
            )
            reviewer_cli_command = self.cli_runner.build_exec_command(
                working_dir="/workspace/project",
                output_schema_path=reviewer_container_schema_path,
                final_output_path=reviewer_container_final_output_path,
                sandbox=resolved_sandbox,
                ask_for_approval=ExperimentConfig.CODEX_ASK_FOR_APPROVAL,
                model=resolved_model_config.get("model", ""),
                emit_json_events=True,
            )
            reviewer_container_inner_command = self._build_container_exec_args(
                reviewer_cli_command
            )
            reviewer_container_codex_home_path = self.docker_runner.host_path_to_container_path(
                reviewer_codex_home_dir,
                project_root=self.project_root,
            )
            reviewer_container_env = self._build_codex_container_env(
                resolved_model_config,
                container_codex_home_path=reviewer_container_codex_home_path,
            )
            reviewer_container_extra_args = self._build_codex_container_extra_args(
                container_entrypoint=container_entrypoint,
                gpu_mode="off",
            )
            reviewer_observable_container_name = self._build_observable_container_name(
                role="reviewer",
                run_id=run_id,
                ordinal=reviewer_round_index,
            )
            reviewer_run_kwargs: dict[str, Any] = {
                "image": ExperimentConfig.CODEX_DOCKER_IMAGE,
                "mount_plan": reviewer_preparation["mount_plan"],
                "inner_command": reviewer_container_inner_command,
                "timeout_seconds": ExperimentConfig.CODEX_DOCKER_TIMEOUT_SECONDS,
                "stdin_text": reviewer_prompt_path.read_text(encoding="utf-8"),
                "stdout_path": reviewer_stdout_path,
                "stderr_path": reviewer_stderr_path,
                "remove_container": not observable_container_mode,
                "env": reviewer_container_env,
                "extra_args": reviewer_container_extra_args,
                "dry_run": False,
            }
            if observable_container_mode and self._docker_runner_accepts_kwarg(
                "container_name"
            ):
                reviewer_run_kwargs["container_name"] = reviewer_observable_container_name
            reviewer_docker_result = self.docker_runner.run_container(**reviewer_run_kwargs)
            if reviewer_stdout_path.exists():
                self._persist_run_text(
                    reviewer_events_path,
                    reviewer_stdout_path.read_text(encoding="utf-8"),
                    run_id=run_id,
                    artifact_scope_id=artifact_scope_id,
                )
            reviewer_cli_validation = self.cli_runner.validate_existing_output(
                output_schema_path=reviewer_schema_copy_path,
                final_output_path=reviewer_final_output_path,
                parsed_output_path=reviewer_parsed_output_path,
            )
            reviewer_output_payload = self._load_json_file(reviewer_parsed_output_path)
            reviewer_verdict = str(reviewer_output_payload.get("verdict", "") or "").strip()
            reviewer_semantically_valid = self._reviewer_output_payload_semantically_valid(
                reviewer_output_payload
            )
            if reviewer_cli_validation.get("schema_valid", False) and reviewer_semantically_valid:
                reviewer_status = "completed"
            else:
                if reviewer_cli_validation.get("schema_valid", False) and not reviewer_semantically_valid:
                    reviewer_cli_validation["schema_valid"] = False
                    reviewer_cli_validation["execution_status"] = "schema_invalid"
                    reviewer_cli_validation["validation_error"] = (
                        "reviewer_semantic_contract_invalid"
                    )
                reviewer_status = str(
                    reviewer_cli_validation.get("execution_status", "") or "schema_invalid"
                ).strip() or "schema_invalid"
        reviewer_latest_message = self._extract_executor_summary(
            executor_output_payload=executor_output_payload,
            cli_validation=cli_validation,
            dry_run=dry_run,
            skip_execution=skip_execution,
        )
        if reviewer_status != "completed" or not reviewer_output_payload:
            synthesized_reviewer_cli_validation, synthesized_reviewer_payload = (
                self._maybe_synthesize_reviewer_output_from_host_review(
                    requested_stage=requested_stage,
                    run_id=run_id,
                    hypothesis=hypothesis,
                    latest_artifact_probe=latest_artifact_probe,
                    latest_message=reviewer_latest_message,
                    reviewer_status=reviewer_status,
                    reviewer_round_index=reviewer_round_index,
                    review_round_limit=review_round_limit,
                    reviewer_cli_validation=reviewer_cli_validation,
                    reviewer_final_output_path=reviewer_final_output_path,
                    reviewer_parsed_output_path=reviewer_parsed_output_path,
                    reviewer_schema_copy_path=reviewer_schema_copy_path,
                    follow_up_context=follow_up_context,
                )
            )
            if synthesized_reviewer_payload and bool(
                synthesized_reviewer_cli_validation.get("schema_valid", False)
            ):
                reviewer_cli_validation = synthesized_reviewer_cli_validation
                reviewer_output_payload = synthesized_reviewer_payload
                reviewer_verdict = str(
                    reviewer_output_payload.get("verdict", "") or ""
                ).strip()
                reviewer_status = "completed"
        execution_status = (
            "skipped"
            if skip_execution
            else ("dry_run" if dry_run else docker_result.get("execution_status", "pending"))
        )
        artifact_status = (
            "schema_valid"
            if bool(cli_validation.get("schema_valid", False))
            else ("pending" if not skip_execution else "unavailable")
        )
        metric_status = (
            "validated"
            if bool(artifact_validation.get("metrics_nonempty", False))
            else ("unavailable" if dry_run or skip_execution else "missing_or_invalid")
        )
        failure_taxonomy = self._build_failure_taxonomy(
            skip_execution=skip_execution,
            dry_run=dry_run,
            current_stage=requested_stage,
            docker_result=docker_result,
            cli_validation=cli_validation,
            artifact_probe=latest_artifact_probe,
            artifact_validation=artifact_validation,
        )
        implementation_review = self._build_implementation_review(
            reviewer_output_payload=reviewer_output_payload,
            reviewer_status=reviewer_status,
            review_attempt=self._resolve_stage_review_attempt(
                current_stage=requested_stage,
                reviewer_round_index=reviewer_round_index,
                follow_up_context=follow_up_context,
            ),
            reviewer_round_index=reviewer_round_index,
            review_round_limit=int(reviewer_input_package.get("review_round_limit", 0) or 0),
            requested_stage=requested_stage,
            artifact_layout=artifact_layout,
            runtime_fingerprint=runtime_fingerprint,
            artifact_validation=artifact_validation,
            validation_design_review=current_stage_context.get(
                "validation_design_review", {}
            ),
        )
        artifact_validation = ArtifactValidator.build_artifact_validation_summary(
            host_artifact_paths,
            current_stage=requested_stage,
            validation_design_review=current_stage_context.get(
                "validation_design_review", {}
            ),
            runtime_fingerprint=runtime_fingerprint,
            review_facets=implementation_review.get("review_facets", {}),
        )
        artifact_validation = self._annotate_artifact_validation_summary(
            artifact_validation,
            requested_stage=requested_stage,
            artifact_scope_id=artifact_scope_id,
            artifact_layout=artifact_layout,
        )
        self._persist_run_json(
            shared_artifact_validation_summary_path,
            artifact_validation,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        supervision_state = self._build_codex_supervision_state(
            current_stage=requested_stage,
            implementation_review=implementation_review,
            reviewer_round_index=reviewer_round_index,
        )
        stage_phase_sequence = extract_stage_phase_sequence_summary(
            supervision_state=supervision_state,
            current_stage=requested_stage,
        )
        experiment_stage_state = self._build_experiment_stage_state_after_review(
            current_stage=requested_stage,
            latest_artifact_probe=latest_artifact_probe,
            implementation_review=implementation_review,
            stage_phase_sequence=stage_phase_sequence,
            validation_design_review=current_stage_context.get(
                "validation_design_review", {}
            ),
            runtime_fingerprint=runtime_fingerprint,
            follow_up_context=follow_up_context,
        )
        if (
            experiment_stage_state
            and not implementation_review
            and str(experiment_stage_state.get("next_action", "") or "").strip()
            in {"", "launch_codex_reviewer"}
        ):
            fallback_host_next_action = str(
                failure_taxonomy.get("host_next_action", "") or ""
            ).strip()
            if fallback_host_next_action:
                experiment_stage_state["next_action"] = fallback_host_next_action
        provisional_host_next_action = str(
            experiment_stage_state.get("next_action", "")
            if isinstance(experiment_stage_state, dict)
            else ""
        ).strip() or str(failure_taxonomy.get("host_next_action", "") or "").strip()
        supervision_decision = (
            {
                "next_action": provisional_host_next_action,
                "immediate_priority": provisional_host_next_action,
                "allow_stage_exit": False,
                "allow_paper_entry": False,
            }
            if provisional_host_next_action
            else {}
        )
        after_persistent_snapshot = snapshot_allowed_trees(write_roots)
        persistent_write_audit = {
            "allowed_roots": dict(write_roots),
            "diff": diff_allowed_tree_group_snapshots(
                before_persistent_snapshot,
                after_persistent_snapshot,
            ),
        }
        if (
            not bool(failure_taxonomy.get("has_failure", False))
            and reviewer_status == "completed"
            and not skip_execution
            and not dry_run
        ):
            execution_status = "completed"

        execution_stage = {
            "status": execution_status,
            "runtime_status": str(
                docker_result.get("execution_status", execution_status) or execution_status
            ),
            "run_id": run_id,
            "artifact_scope_id": artifact_scope_id,
            "current_stage": requested_stage,
            "executor_session_index": executor_session_index,
            "executor_attempt_index": executor_attempt_index,
            "executor_session_reused": executor_session_reused,
            "executor_session_container_name": executor_session_container_name,
            "executor_runtime_repair_attempted": bool(
                executor_runtime_repair.get("attempted", False)
            ),
            "executor_runtime_repair_completed": bool(
                executor_runtime_repair.get("completed", False)
            ),
            "dependency_auto_repair_attempted": bool(
                dependency_auto_repair.get("attempted", False)
            ),
            "dependency_auto_repair_completed": bool(
                dependency_auto_repair.get("completed", False)
            ),
            "stage_max_revise_rounds": int(
                reviewer_input_package.get("review_round_limit", 0) or 0
            ),
            "stage_review_attempts_used": int(
                implementation_review.get("review_attempt", 0) or 0
            ),
            "reviewer_round_index": reviewer_round_index,
            "resume_policy": resume_policy,
            "objective_context": objective_context,
            "current_stage_context": current_stage_context,
            "requested_codex_sandbox": requested_sandbox,
            "codex_sandbox": resolved_sandbox,
            "docker_preparation": preparation,
            "docker_result": docker_result,
            "artifact_layout": artifact_layout,
            "codex_cli_plan": {
                "command": cli_plan_command,
                "resolved_command": cli_command,
                "requested_sandbox": requested_sandbox,
                "sandbox": resolved_sandbox,
                "sandbox_resolution_reason": sandbox_resolution_reason,
                "container_exec_args": container_inner_command,
                "container_env": CodexDockerRunner.sanitize_persisted_env_mapping(
                    container_env
                ),
                "container_extra_args": container_extra_args,
                "executor_codex_home_dir": str(executor_codex_home_dir),
                "container_codex_home_path": container_codex_home_path,
                "executor_session_index": executor_session_index,
                "executor_attempt_index": executor_attempt_index,
                "executor_session_reused": executor_session_reused,
                "executor_session_container_name": executor_session_container_name,
                "skill_pack": executor_skill_pack,
                "observable_container_mode": observable_container_mode,
                "observable_container_name": (
                    observable_container_name if observable_container_mode else ""
                ),
                "host_output_schema_path": str(host_schema_path),
                "container_output_schema_path": container_schema_path,
                "host_prompt_path": str(host_prompt_path),
                "host_final_output_path": str(host_final_output_path),
                "container_final_output_path": container_final_output_path,
                "host_events_path": str(host_events_path),
                "host_stdout_path": str(host_stdout_path),
                "host_stderr_path": str(host_stderr_path),
                "host_stderr_warnings_path": str(
                    docker_result.get("stderr_warnings_path", "") or ""
                ),
                "host_parsed_output_path": str(host_parsed_output_path),
            },
            "codex_cli_validation": cli_validation,
            "executor_runtime_repair": executor_runtime_repair,
            "dependency_auto_repair": dependency_auto_repair,
            "artifact_status": artifact_status,
            "artifact_probe_initial": initial_artifact_probe,
            "artifact_probe": latest_artifact_probe,
            "artifact_probe_summary": artifact_probe_summary,
            "artifact_validation": artifact_validation,
            "metric_status": metric_status,
            "failure_taxonomy": failure_taxonomy,
            "implementation_review": implementation_review,
            "stage_phase_sequence": stage_phase_sequence,
            "experiment_stage_state": experiment_stage_state,
            "supervision_state": supervision_state,
            "supervision_decision": supervision_decision,
            "persistent_write_audit": persistent_write_audit,
            "reviewer": {
                "status": reviewer_status,
                "preparation": reviewer_preparation,
                "input_package_json": str(reviewer_input_package_path),
                "prompt_txt": str(reviewer_prompt_path),
                "output_schema_json": str(reviewer_schema_copy_path),
                "docker_result": reviewer_docker_result,
                "cli_validation": reviewer_cli_validation,
                "skill_pack": reviewer_skill_pack,
                "verdict": reviewer_verdict,
                "output_payload": reviewer_output_payload,
                "artifacts": {
                    "final_output_json": str(reviewer_final_output_path),
                    "parsed_output_json": str(reviewer_parsed_output_path),
                    "events_jsonl": str(reviewer_events_path),
                    "stdout_txt": str(reviewer_stdout_path),
                    "stderr_txt": str(reviewer_stderr_path),
                    "stderr_warnings_txt": str(
                        reviewer_docker_result.get("stderr_warnings_path", "") or ""
                    ),
                },
            },
            "host_status": {},
            "artifacts": {
                "stage_context_json": str(stage_context_path),
                "stage_handoff_json": str(stage_handoff_path),
                "stage_record_json": str(stage_record_path),
                "transition_gate_snapshot_json": str(transition_gate_snapshot_path),
                "executor_brief_json": str(executor_brief_path),
                "dataset_access_policy_json": str(dataset_access_policy_path),
                "stage1_dataset_slice_plan_json": str(stage1_dataset_slice_plan_path),
                "current_stage_context_json": str(stage_context_path),
                "prior_stage_summary_json": str(stage_handoff_path),
                "input_package_json": str(stage_context_path),
                "resume_policy_json": str(shared_resume_policy_path),
                "artifact_probe_initial_json": str(shared_artifact_probe_initial_path),
                "artifact_probe_latest_json": str(shared_artifact_probe_latest_path),
                "artifact_validation_summary_json": str(
                    shared_artifact_validation_summary_path
                ),
                "validation_design_review_json": str(
                    shared_validation_design_review_path
                ),
                "runtime_fingerprint_json": str(
                    current_stage_context.get("runtime_fingerprint_json", "") or ""
                ),
                "materials_ledger_json": str(shared_materials_ledger_path),
                "experiment_materials_handoff_json": str(shared_materials_handoff_path),
                "final_closure_json": str(shared_final_closure_path),
                "prompt_txt": str(host_prompt_path),
                "output_schema_json": str(host_schema_path),
                "final_output_json": str(host_final_output_path),
                "parsed_output_json": str(host_parsed_output_path),
                "events_jsonl": str(host_events_path),
                "stdout_txt": str(host_stdout_path),
                "stderr_txt": str(host_stderr_path),
                "stderr_warnings_txt": str(
                    docker_result.get("stderr_warnings_path", "") or ""
                ),
            },
        }
        execution_stage["stage_snapshot"] = dict(experiment_stage_state)
        experiment_state = build_host_experiment_state_from_execution_stage(
            execution_stage
        )
        execution_stage["experiment_state"] = experiment_state
        host_transition_gate = (
            experiment_state.get("host_transition_gate", {})
            if isinstance(experiment_state.get("host_transition_gate", {}), dict)
            else {}
        )
        if self._should_prefer_host_transition_truth_over_runtime_failure(
            failure_taxonomy=failure_taxonomy,
            artifact_validation=artifact_validation,
            reviewer_verdict=reviewer_verdict,
            host_transition_gate=host_transition_gate,
        ):
            failure_taxonomy = self._build_reconciled_transition_ready_failure_taxonomy(
                failure_taxonomy=failure_taxonomy,
                host_transition_gate=host_transition_gate,
            )
            execution_stage["status"] = "completed"
            execution_stage["failure_taxonomy"] = failure_taxonomy
            experiment_state = build_host_experiment_state_from_execution_stage(
                execution_stage
            )
            execution_stage["experiment_state"] = experiment_state
            host_transition_gate = (
                experiment_state.get("host_transition_gate", {})
                if isinstance(experiment_state.get("host_transition_gate", {}), dict)
                else {}
            )
        resolved_host_next_action = str(
            host_transition_gate.get("next_action", "")
            or failure_taxonomy.get("host_next_action", "")
            or ""
        ).strip()
        execution_stage["host_transition_gate"] = dict(host_transition_gate)
        stage_record_payload = build_stage_material_record(
            stage_name=requested_stage,
            entry_hypothesis=str(
                current_stage_context.get("entry_hypothesis", "") or hypothesis
            ).strip(),
            hypothesis=hypothesis,
            artifact_scope_id=artifact_scope_id,
            project_root=self.project_root,
            experiment_results={
                "hypothesis": hypothesis,
                "artifact_scope_id": artifact_scope_id,
                "stage_snapshot": dict(experiment_stage_state),
                "host_transition_gate": dict(host_transition_gate),
                "stages": {
                    "execution": execution_stage,
                },
            },
        )
        self._persist_run_json(
            stage_record_path,
            stage_record_payload,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        execution_stage["stage_record"] = stage_record_payload
        self._persist_run_json(
            transition_gate_snapshot_path,
            {
                "schema_version": "transition_gate_snapshot_v1",
                "stage_name": requested_stage,
                "host_transition_gate": host_transition_gate,
                "artifact_probe_summary": artifact_probe_summary,
                "artifact_validation": artifact_validation,
                "implementation_review": implementation_review,
            },
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        materials_ledger_payload = {
            "schema_version": "materials_ledger_v1",
            "experiment_id": experiment_id,
            "run_id": run_id,
            "artifact_scope_id": artifact_scope_id,
            "current_stage": requested_stage,
            "stage_records": load_stage_material_records(
                run_id=run_id,
                project_root=self.project_root,
            ),
        }
        self._persist_run_json(
            shared_materials_ledger_path,
            materials_ledger_payload,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        effective_execution_status = str(
            execution_stage.get("status", execution_status) or execution_status
        ).strip() or str(execution_status or "").strip()
        host_status = {
            "run_id": run_id,
            "checkpoint_experiment_id": experiment_id,
            "artifact_scope_id": artifact_scope_id,
            "current_stage": requested_stage,
            "status": effective_execution_status,
            "runtime_status": str(docker_result.get("execution_status", execution_status) or execution_status),
            "requested_codex_sandbox": requested_sandbox,
            "codex_sandbox": resolved_sandbox,
            "runtime_warning_count": int(
                docker_result.get("stderr_warning_count", 0) or 0
            ),
            "runtime_warnings": [
                str(item).strip()
                for item in docker_result.get("nonfatal_warnings", [])
                if str(item).strip()
            ]
            if isinstance(docker_result.get("nonfatal_warnings", []), list)
            else [],
            "gpu_mode": resolved_gpu_mode,
            "artifact_status": artifact_status,
            "artifact_probe_status": (
                "ready" if bool(latest_artifact_probe.get("ready", False)) else "not_ready"
            ),
            "artifact_validation_status": (
                "ready" if bool(artifact_validation.get("ready", False)) else "not_ready"
            ),
            "metric_status": metric_status,
            "experiment_backend": "codex",
            "resume_requested": bool(resume_policy.get("resume_requested", False)),
            "resume_mode": str(resume_policy.get("resume_mode", "") or ""),
            "executor_session_index": executor_session_index,
            "executor_attempt_index": executor_attempt_index,
            "executor_session_reused": executor_session_reused,
            "executor_session_container_name": executor_session_container_name,
            "executor_runtime_repair_attempted": bool(
                executor_runtime_repair.get("attempted", False)
            ),
            "executor_runtime_repair_completed": bool(
                executor_runtime_repair.get("completed", False)
            ),
            "dependency_auto_repair_attempted": bool(
                dependency_auto_repair.get("attempted", False)
            ),
            "dependency_auto_repair_completed": bool(
                dependency_auto_repair.get("completed", False)
            ),
            "stage_max_revise_rounds": int(
                reviewer_input_package.get("review_round_limit", 0) or 0
            ),
            "stage_review_attempts_used": int(
                implementation_review.get("review_attempt", 0) or 0
            ),
            "reviewer_round_index": reviewer_round_index,
            "status_bucket": failure_taxonomy["status_bucket"],
            "has_failure": bool(failure_taxonomy["has_failure"]),
            "failure_type": failure_taxonomy["failure_type"],
            "failure_stage": failure_taxonomy["failure_stage"],
            "failure_reason": failure_taxonomy["failure_reason"],
            "failure_summary": failure_taxonomy["summary"],
            "host_next_action": resolved_host_next_action,
            "host_transition_gate_status": str(
                host_transition_gate.get("gate_status", "") or ""
            ),
            "host_artifact_root": str(build_codex_runs_root(project_root=self.project_root) / run_id),
            "stage_context_json": str(stage_context_path),
            "stage_handoff_json": str(stage_handoff_path),
            "stage_record_json": str(stage_record_path),
            "transition_gate_snapshot_json": str(transition_gate_snapshot_path),
            "executor_brief_json": str(executor_brief_path),
            "dataset_access_policy_json": str(dataset_access_policy_path),
            "stage1_dataset_slice_plan_json": str(stage1_dataset_slice_plan_path),
            "current_stage_context_json": str(stage_context_path),
            "prior_stage_summary_json": str(stage_handoff_path),
            "input_package_json": str(stage_context_path),
            "resume_policy_json": str(shared_resume_policy_path),
            "artifact_probe_latest_json": str(shared_artifact_probe_latest_path),
            "artifact_validation_summary_json": str(
                shared_artifact_validation_summary_path
            ),
            "validation_design_review_json": str(
                shared_validation_design_review_path
            ),
            "runtime_fingerprint_json": str(
                current_stage_context.get("runtime_fingerprint_json", "") or ""
            ),
            "materials_ledger_json": str(shared_materials_ledger_path),
            "experiment_materials_handoff_json": str(shared_materials_handoff_path),
            "final_closure_json": str(shared_final_closure_path),
            "reviewer_status": reviewer_status,
            "reviewer_verdict": reviewer_verdict,
            "implementation_review_gate_status": str(
                implementation_review.get("gate_status", "") or ""
            ),
            "implementation_review_verdict": str(
                implementation_review.get("findings_verdict", "") or ""
            ),
            "reviewer_round_dir": str(reviewer_root_dir),
            "executor_session_dir": str(
                executor_layout.get("session_root_dir", executor_root_dir)
            ),
            "executor_attempt_dir": str(
                executor_layout.get("attempt_root_dir", executor_root_dir)
            ),
            "observable_container_mode": observable_container_mode,
            "observable_container_name": (
                observable_container_name if observable_container_mode else ""
            ),
        }
        execution_stage["host_status"] = host_status
        self._persist_host_status(run_id=run_id, status_payload=host_status)
        execution_input_package_fields = build_execution_input_package_mirror(
            input_package
        )

        results: dict[str, Any] = {
            "hypothesis": hypothesis,
            "domain": domain,
            "user_goal": user_goal,
            "experiment_id": experiment_id,
            "artifact_scope_id": artifact_scope_id,
            "experiment_backend": "codex",
            "resume_context": normalized_resume_context,
            "resume_policy": resume_policy,
            "experiment_objective": objective_context,
            "benchmark_evidence_bundle": normalized_benchmark_evidence_bundle,
            **execution_input_package_fields,
            "stages": {
                "execution": execution_stage,
                "analysis": {
                    "status": "skipped" if dry_run else "pending",
                    "reason": "codex_execution_skeleton_only" if dry_run else "",
                },
                "performance_report": (
                    "Codex execution skeleton prepared; no real execution was attempted."
                    if dry_run
                    else "Codex execution attempted."
                ),
            },
            "key_findings": (
                ["Codex execution skeleton prepared; workspace, mounts, and CLI plan are available."]
                if dry_run
                else ["Codex execution was attempted through the docker runner."]
            ),
            "stage_snapshot": dict(experiment_stage_state),
            "stage_snapshot_consistency": dict(
                experiment_state.get("snapshot_summary_consistency", {})
                if isinstance(experiment_state.get("snapshot_summary_consistency", {}), dict)
                else {}
            ),
            "host_transition_gate": dict(host_transition_gate),
            "experiment_state": experiment_state,
            "final_closure": {
                "status": effective_execution_status,
                "reason": "codex_batch2_skeleton",
            },
        }
        self._persist_run_summary(run_id=run_id, results_payload=results)
        if self._stage_loop_session_management_depth == 0:
            self._cleanup_executor_stage_session(
                run_id=run_id,
                current_stage=requested_stage,
            )
        return results

    @staticmethod
    def _fingerprint_hypothesis(hypothesis: str) -> str:
        normalized = str(hypothesis or "").strip().encode("utf-8")
        return hashlib.sha1(normalized).hexdigest()[:12]

    @staticmethod
    def _resolve_experiment_id(
        *,
        resume_from: Optional[str],
        domain: str,
    ) -> str:
        explicit_resume = str(resume_from or "").strip()
        if explicit_resume:
            return explicit_resume
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"{str(domain or 'experiment').strip()}_{timestamp}"

    @staticmethod
    def _build_run_id(experiment_id: str, hypothesis_fingerprint: str) -> str:
        return f"{str(experiment_id or 'experiment').strip()}__{hypothesis_fingerprint}"

    @staticmethod
    def _normalize_requested_stage(start_stage: Optional[str]) -> str:
        normalized = normalize_stage(start_stage)
        entry_stage = to_experiment_entry_stage(normalized or "stage1_basic_validation")
        return str(entry_stage or "stage1_basic_validation").strip()

    @staticmethod
    def _resolve_stage_loop_mode(
        *,
        stage_policy: Optional[dict[str, Any]],
        skip_execution: bool,
    ) -> str:
        if skip_execution:
            return "single_stage"
        stage_policy = stage_policy if isinstance(stage_policy, dict) else {}
        normalized = str(
            stage_policy.get("codex_stage_loop_mode", "") or "single_stage"
        ).strip().lower()
        if normalized in {"single_stage", "host_auto_transition"}:
            return normalized
        return "single_stage"

    @staticmethod
    def _resolve_stage_loop_max_iterations(
        stage_policy: Optional[dict[str, Any]],
    ) -> int:
        stage_policy = stage_policy if isinstance(stage_policy, dict) else {}
        default_iterations = max(1, len(get_default_stage_sequence()) * 2)
        try:
            value = int(
                stage_policy.get("codex_stage_loop_max_iterations", default_iterations)
                or default_iterations
            )
        except (TypeError, ValueError):
            value = default_iterations
        return max(1, min(value, 50))

    @staticmethod
    def _extract_stage_loop_transition_view(result: dict[str, Any] | Any) -> dict[str, Any]:
        result = result if isinstance(result, dict) else {}
        host_transition_gate = (
            result.get("host_transition_gate", {})
            if isinstance(result.get("host_transition_gate", {}), dict)
            else (
                result.get("experiment_state", {}).get("host_transition_gate", {})
                if isinstance(result.get("experiment_state", {}), dict)
                and isinstance(
                    result.get("experiment_state", {}).get("host_transition_gate", {}),
                    dict,
                )
                else (
                    result.get("stages", {}).get("execution", {}).get(
                        "host_transition_gate",
                        {},
                    )
                    if isinstance(result.get("stages", {}), dict)
                    and isinstance(result.get("stages", {}).get("execution", {}), dict)
                    and isinstance(
                        result.get("stages", {}).get("execution", {}).get(
                            "host_transition_gate",
                            {},
                        ),
                        dict,
                    )
                    else {}
                )
            )
        )
        if host_transition_gate:
            return {
                "host_transition_gate_available": True,
                "current_stage": str(
                    host_transition_gate.get("current_stage", "") or ""
                ).strip(),
                "next_stage": str(
                    host_transition_gate.get("candidate_next_stage", "") or ""
                ).strip(),
                "next_action": str(
                    host_transition_gate.get("next_action", "") or ""
                ).strip(),
                "gate_status": str(
                    host_transition_gate.get("gate_status", "") or ""
                ).strip(),
                "route_reason": str(
                    host_transition_gate.get("route_reason", "") or ""
                ).strip(),
                "transition_candidate": bool(
                    host_transition_gate.get("stage_transition_candidate", False)
                ),
                "same_stage_repair_allowed": bool(
                    host_transition_gate.get("same_stage_repair_allowed", True)
                ),
            }
        stage_snapshot = (
            result.get("stage_snapshot", {})
            if isinstance(result.get("stage_snapshot", {}), dict)
            else {}
        )
        experiment_state = (
            result.get("experiment_state", {})
            if isinstance(result.get("experiment_state", {}), dict)
            else {}
        )
        current_stage = str(
            stage_snapshot.get("current_stage", "")
            or experiment_state.get("current_stage", "")
            or ""
        ).strip()
        next_stage = str(
            stage_snapshot.get("candidate_next_stage", "")
            or experiment_state.get("candidate_next_stage", "")
            or ""
        ).strip()
        next_action = str(
            stage_snapshot.get("next_action", "")
            or experiment_state.get("next_recommended_action", "")
            or ""
        ).strip()
        transition_candidate = bool(
            stage_snapshot.get("stage_transition_candidate", False)
            or experiment_state.get("stage_transition_candidate", False)
        )
        return {
            "host_transition_gate_available": False,
            "current_stage": current_stage,
            "next_stage": "",
            "next_action": next_action,
            "gate_status": "",
            "route_reason": "",
            "transition_candidate": False,
            "same_stage_repair_allowed": True,
        }

    @staticmethod
    def _stage_loop_view_is_terminal_completed_packaging(
        transition_view: dict[str, Any] | Any,
    ) -> bool:
        view = transition_view if isinstance(transition_view, dict) else {}
        next_stage = str(view.get("next_stage", "") or "").strip()
        if next_stage != "completed":
            return False
        if bool(view.get("transition_candidate", False)):
            return True

        current_stage = normalize_stage(view.get("current_stage", "")) or str(
            view.get("current_stage", "") or ""
        ).strip()
        next_action = str(view.get("next_action", "") or "").strip()
        route_reason = str(view.get("route_reason", "") or "").strip()
        terminal_ready_actions = {
            get_stage_complete_action(current_stage, fallback=""),
            get_stage_continue_action("completed", fallback=""),
            "return_structured_experiment_result",
        }
        return route_reason == "completed_packaging_ready" or next_action in {
            action for action in terminal_ready_actions if str(action).strip()
        }

    @staticmethod
    def _build_stage_loop_follow_up_context(
        *,
        previous_follow_up_context: Optional[dict[str, Any]],
        stage_result: dict[str, Any],
        next_stage: str,
        source_stage: str = "",
    ) -> dict[str, Any]:
        previous = (
            dict(previous_follow_up_context)
            if isinstance(previous_follow_up_context, dict)
            else {}
        )
        stage_snapshot = (
            stage_result.get("stage_snapshot", {})
            if isinstance(stage_result.get("stage_snapshot", {}), dict)
            else {}
        )
        experiment_state = (
            stage_result.get("experiment_state", {})
            if isinstance(stage_result.get("experiment_state", {}), dict)
            else {}
        )
        execution_stage = (
            stage_result.get("stages", {}).get("execution", {})
            if isinstance(stage_result.get("stages", {}), dict)
            and isinstance(stage_result.get("stages", {}).get("execution", {}), dict)
            else {}
        )
        stage_record = (
            execution_stage.get("stage_record", {})
            if isinstance(execution_stage.get("stage_record", {}), dict)
            else {}
        )
        transition_view = CodexExperimentAgent._extract_stage_loop_transition_view(
            stage_result
        )
        current_stage = str(
            source_stage
            or transition_view.get("current_stage", "")
            or stage_snapshot.get("current_stage", "")
            or ""
        ).strip()
        host_next_action = str(
            transition_view.get("next_action", "")
            or stage_snapshot.get("next_action", "")
            or ""
        ).strip()
        current_generated_dir = str(
            (
                execution_stage.get("artifact_layout", {})
                if isinstance(execution_stage.get("artifact_layout", {}), dict)
                else {}
            ).get("stage_generated_dir_host_path", "")
            or ""
        ).strip()
        carried_generated_dirs = [current_generated_dir] if current_generated_dir else []
        merged = dict(previous)
        merged["prior_stage_summary"] = {
            "current_stage": current_stage,
            "stage_snapshot": stage_snapshot,
            "experiment_state": experiment_state,
            "executor_session_index": int(
                execution_stage.get("executor_session_index", 0) or 0
            ),
            "executor_attempt_index": int(
                execution_stage.get("executor_attempt_index", 0) or 0
            ),
            "implementation_review": (
                execution_stage.get("implementation_review", {})
                if isinstance(execution_stage.get("implementation_review", {}), dict)
                else {}
            ),
            "artifact_validation": (
                execution_stage.get("artifact_validation", {})
                if isinstance(execution_stage.get("artifact_validation", {}), dict)
                else {}
            ),
            "host_next_action": host_next_action,
            "current_stage_generated_dir": current_generated_dir,
            "carryover_manifest": {
                "selected_generated_dirs": carried_generated_dirs,
                "selected_artifact_keys": [
                    "metrics_json",
                    "dataset_manifest_json",
                    "run_manifest_json",
                    "report_md",
                ],
            },
            "accepted_hypothesis": str(stage_record.get("exit_hypothesis", "") or "").strip(),
            "stage_record": stage_record,
        }
        merged["resume_stage"] = next_stage
        merged["requested_stage"] = next_stage
        if next_stage == current_stage and host_next_action:
            merged["follow_up_intent"] = "resume_stage_contract_retry"
            merged["recommended_next_action"] = host_next_action
            merged["state_aware_route"] = "stage_contract_incomplete"
        else:
            merged.pop("follow_up_intent", None)
            merged.pop("recommended_next_action", None)
            merged.pop("state_aware_route", None)
        merged["stage_loop_context"] = {
            "previous_stage": current_stage,
            "next_stage": str(next_stage or "").strip(),
            "host_auto_transition": True,
        }
        merged["carried_generated_dirs"] = carried_generated_dirs
        prior_stage_loop = (
            previous.get("stage_loop", {})
            if isinstance(previous.get("stage_loop", {}), dict)
            else {}
        )
        prior_history = (
            prior_stage_loop.get("history", [])
            if isinstance(prior_stage_loop.get("history", []), list)
            else []
        )
        stage_loop_history = [
            dict(item)
            for item in prior_history
            if isinstance(item, dict)
        ]
        stage_loop_history.append(
            {
                "iteration": len(stage_loop_history) + 1,
                "current_stage": current_stage,
                "next_stage": str(next_stage or "").strip(),
                "transition_candidate": bool(
                    transition_view.get("transition_candidate", False)
                ),
                "host_next_action": host_next_action,
                "experiment_id": str(stage_result.get("experiment_id", "") or "").strip(),
                "artifact_scope_id": str(stage_result.get("artifact_scope_id", "") or "").strip(),
                "executor_session_index": int(
                    execution_stage.get("executor_session_index", 0) or 0
                ),
                "executor_attempt_index": int(
                    execution_stage.get("executor_attempt_index", 0) or 0
                ),
            }
        )
        merged["stage_loop"] = {
            "mode": "host_auto_transition",
            "history": stage_loop_history,
            "terminal_stage_ready": (
                str(next_stage or "").strip() == "completed"
                and bool(transition_view.get("transition_candidate", False))
            ),
            "visited_stages": [
                str(item.get("current_stage", "") or "").strip()
                for item in stage_loop_history
                if str(item.get("current_stage", "") or "").strip()
            ],
        }
        return merged

    @staticmethod
    def _stage_allows_hypothesis_evolution(stage: Any) -> bool:
        normalized_stage = normalize_stage(stage) or str(stage or "").strip()
        return normalized_stage in {
            "stage2_real_dataset_validation",
            "stage3_systematic_tuning",
            "stage4_research_exploration",
            "stage5_component_ablation",
        }

    @classmethod
    def _resolve_committed_hypothesis_from_stage_record(
        cls,
        stage_record: Any,
    ) -> str:
        stage_record = stage_record if isinstance(stage_record, dict) else {}
        stage_name = normalize_stage(stage_record.get("stage_name", "")) or str(
            stage_record.get("stage_name", "") or ""
        ).strip()
        if not cls._stage_allows_hypothesis_evolution(stage_name):
            return ""

        hypothesis_submission = (
            stage_record.get("hypothesis_submission", {})
            if isinstance(stage_record.get("hypothesis_submission", {}), dict)
            else {}
        )
        submission_status = str(
            hypothesis_submission.get("status", "") or ""
        ).strip().lower()
        committed_hypothesis = str(
            hypothesis_submission.get("committed_hypothesis", "") or ""
        ).strip()
        exit_hypothesis = str(stage_record.get("exit_hypothesis", "") or "").strip()
        if submission_status == "committed":
            return committed_hypothesis or exit_hypothesis

        carryover_manifest = (
            stage_record.get("carryover_manifest", {})
            if isinstance(stage_record.get("carryover_manifest", {}), dict)
            else {}
        )
        if bool(carryover_manifest.get("stage_transition_committed", False)):
            return exit_hypothesis
        return ""

    def _resolve_effective_stage_hypothesis(
        self,
        *,
        hypothesis: str,
        requested_stage: str,
        run_id: str,
        follow_up_context: Optional[dict[str, Any]],
    ) -> str:
        fallback_hypothesis = str(hypothesis or "").strip()
        normalized_requested_stage = normalize_stage(requested_stage) or str(
            requested_stage or ""
        ).strip()
        prior_stage_summary = self._extract_prior_stage_summary(follow_up_context)
        prior_stage = normalize_stage(prior_stage_summary.get("current_stage", "")) or str(
            prior_stage_summary.get("current_stage", "") or ""
        ).strip()
        accepted_hypothesis = str(
            prior_stage_summary.get("accepted_hypothesis", "") or ""
        ).strip()
        if (
            accepted_hypothesis
            and prior_stage
            and prior_stage != normalized_requested_stage
            and self._stage_allows_hypothesis_evolution(prior_stage)
        ):
            return accepted_hypothesis

        if (
            normalized_requested_stage not in EXPERIMENT_SUBSTAGE_ORDER
            or not run_id
            or not isinstance(getattr(self, "project_root", None), Path)
        ):
            return fallback_hypothesis

        requested_index = EXPERIMENT_SUBSTAGE_ORDER.index(normalized_requested_stage)
        if requested_index <= 0:
            return fallback_hypothesis

        for prior_stage_name in reversed(EXPERIMENT_SUBSTAGE_ORDER[:requested_index]):
            stage_record = self._load_json_file(
                build_codex_stage_record_path(
                    run_id,
                    prior_stage_name,
                    project_root=self.project_root,
                )
            )
            committed_hypothesis = self._resolve_committed_hypothesis_from_stage_record(
                stage_record
            )
            if committed_hypothesis:
                return committed_hypothesis
        return fallback_hypothesis

    def _resolve_next_stage_hypothesis(
        self,
        *,
        stage_result: dict[str, Any],
        source_stage: str,
        fallback_hypothesis: str,
    ) -> str:
        execution_stage = (
            stage_result.get("stages", {}).get("execution", {})
            if isinstance(stage_result.get("stages", {}), dict)
            and isinstance(stage_result.get("stages", {}).get("execution", {}), dict)
            else {}
        )
        run_id = str(execution_stage.get("run_id", "") or "").strip()
        if run_id and isinstance(getattr(self, "project_root", None), Path):
            persisted_record = self._load_json_file(
                build_codex_stage_record_path(
                    run_id,
                    source_stage,
                    project_root=self.project_root,
                )
            )
            committed_hypothesis = self._resolve_committed_hypothesis_from_stage_record(
                persisted_record
            )
            if committed_hypothesis:
                return committed_hypothesis
            if self._stage_allows_hypothesis_evolution(source_stage):
                return str(fallback_hypothesis or "").strip()
            exit_hypothesis = str(
                persisted_record.get("exit_hypothesis", "") or ""
            ).strip()
            if exit_hypothesis:
                return exit_hypothesis
        final_hypothesis = (
            stage_result.get("experiment_materials_handoff", {}).get("final_hypothesis", {})
            if isinstance(stage_result.get("experiment_materials_handoff", {}), dict)
            else {}
        )
        if isinstance(final_hypothesis, dict):
            text = str(final_hypothesis.get("text", "") or "").strip()
            if text:
                return text
        return str(fallback_hypothesis or "").strip()

    def _persist_stage_transition_material_commit(
        self,
        *,
        run_id: str,
        current_stage: str,
        next_stage: str,
        artifact_scope_id: str,
        host_transition_gate: dict[str, Any],
        execution_stage: dict[str, Any],
    ) -> None:
        if not run_id or not isinstance(getattr(self, "project_root", None), Path):
            return
        stage_record_path = build_codex_stage_record_path(
            run_id,
            current_stage,
            project_root=self.project_root,
        )
        stage_record = self._load_json_file(stage_record_path)
        if stage_record:
            carryover_manifest = (
                stage_record.get("carryover_manifest", {})
                if isinstance(stage_record.get("carryover_manifest", {}), dict)
                else {}
            )
            carryover_manifest["stage_transition_committed"] = True
            carryover_manifest["next_stage"] = next_stage
            carryover_manifest["host_transition_gate_route_reason"] = str(
                host_transition_gate.get("route_reason", "") or ""
            ).strip()
            stage_record["carryover_manifest"] = carryover_manifest
            review_outcome = (
                stage_record.get("review_outcome", {})
                if isinstance(stage_record.get("review_outcome", {}), dict)
                else {}
            )
            implementation_review = (
                execution_stage.get("implementation_review", {})
                if isinstance(execution_stage.get("implementation_review", {}), dict)
                else {}
            )
            review_outcome["gate_status"] = str(
                implementation_review.get("gate_status", review_outcome.get("gate_status", "")) or ""
            ).strip()
            stage_record["review_outcome"] = review_outcome
            if self._stage_allows_hypothesis_evolution(current_stage):
                proposal = (
                    stage_record.get("hypothesis_update_proposal", {})
                    if isinstance(stage_record.get("hypothesis_update_proposal", {}), dict)
                    else {}
                )
                proposal_status = str(proposal.get("status", "") or "").strip().lower()
                stage_record["hypothesis_submission"] = {
                    "status": "committed",
                    "accepted_by": "host_stage_transition",
                    "source": (
                        "executor_proposal"
                        if proposal_status == "proposed"
                        and str(proposal.get("proposed_text", "") or "").strip()
                        else "unchanged"
                    ),
                    "next_stage": next_stage,
                    "committed_hypothesis": str(
                        stage_record.get("exit_hypothesis", "") or ""
                    ).strip(),
                }
            self._persist_run_json(
                stage_record_path,
                stage_record,
                run_id=run_id,
                artifact_scope_id=artifact_scope_id,
            )
        transition_gate_snapshot_path = build_codex_stage_transition_gate_snapshot_path(
            run_id,
            current_stage,
            project_root=self.project_root,
        )
        self._persist_run_json(
            transition_gate_snapshot_path,
            {
                "schema_version": "transition_gate_snapshot_v1",
                "stage_name": current_stage,
                "next_stage": next_stage,
                "stage_transition_committed": True,
                "host_transition_gate": host_transition_gate,
            },
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        shared_materials_ledger_path = build_codex_shared_materials_ledger_path(
            run_id,
            project_root=self.project_root,
        )
        self._persist_run_json(
            shared_materials_ledger_path,
            {
                "schema_version": "materials_ledger_v1",
                "run_id": run_id,
                "artifact_scope_id": artifact_scope_id,
                "current_stage": current_stage,
                "stage_records": load_stage_material_records(
                    run_id=run_id,
                    project_root=self.project_root,
                ),
            },
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )

    @staticmethod
    def _build_stage_boundary_follow_up_plan(
        *,
        experiment_id: str,
        target_stage: str,
        recommended_next_action: str,
    ) -> dict[str, Any]:
        normalized_stage = normalize_stage(target_stage) or str(target_stage or "").strip()
        next_action = str(
            recommended_next_action or get_stage_continue_action(normalized_stage) or ""
        ).strip()
        return {
            "plan_type": "resume_stage_boundary_restart",
            "resume_from": str(experiment_id or "").strip(),
            "follow_up_intent": "restart_from_stage_boundary",
            "start_stage": normalized_stage,
            "sandbox_mode": "new",
            "recommended_next_action": next_action,
            "state_aware_route": "stage_boundary_restart",
            "reason": next_action,
            "reuse_existing_experiment_context": True,
        }

    def _persist_stage_boundary_resume_snapshot(
        self,
        *,
        result: dict[str, Any],
        current_stage: str,
        next_stage: str,
    ) -> str:
        normalized_next_stage = normalize_stage(next_stage) or str(next_stage or "").strip()
        if normalized_next_stage not in EXPERIMENT_SUBSTAGE_ORDER:
            return ""
        project_root = getattr(self, "project_root", None)
        if not isinstance(project_root, Path):
            return ""
        execution_stage = (
            result.get("stages", {}).get("execution", {})
            if isinstance(result.get("stages", {}), dict)
            and isinstance(result.get("stages", {}).get("execution", {}), dict)
            else {}
        )
        current_stage_context = (
            execution_stage.get("current_stage_context", {})
            if isinstance(execution_stage.get("current_stage_context", {}), dict)
            else {}
        )
        experiment_id = str(
            result.get("experiment_id", "")
            or current_stage_context.get("experiment_id", "")
            or ""
        ).strip()
        if not experiment_id:
            return ""

        checkpoint_module = None
        coordinator_module = None
        try:
            from core.checkpoint import ExperimentCheckpoint as checkpoint_module
            from agents.experiment_coordinator import (
                ExperimentCoordinator as coordinator_module,
            )
        except Exception:
            return ""

        checkpoint_store = checkpoint_module(
            checkpoint_dir=str(project_root / "experiment_checkpoints")
        )
        base_checkpoint = checkpoint_store.load_checkpoint(experiment_id) or {}
        base_payload = (
            base_checkpoint.get("data", {})
            if isinstance(base_checkpoint.get("data", {}), dict)
            else {}
        )

        next_stage_hypothesis = self._resolve_next_stage_hypothesis(
            stage_result=result,
            source_stage=current_stage,
            fallback_hypothesis=str(
                current_stage_context.get("active_hypothesis", "")
                or current_stage_context.get("hypothesis", "")
                or result.get("hypothesis", "")
                or ""
            ).strip(),
        )
        user_goal = str(
            base_payload.get("user_goal", "")
            or current_stage_context.get("user_goal", "")
            or ""
        ).strip()
        goal = str(base_payload.get("goal", "") or user_goal or "").strip()
        domain = str(
            base_payload.get("domain", "")
            or current_stage_context.get("domain", "")
            or result.get("domain", "")
            or "protein_structure"
        ).strip()
        benchmark_evidence_bundle = (
            result.get("benchmark_evidence_bundle", {})
            if isinstance(result.get("benchmark_evidence_bundle", {}), dict)
            else {}
        )
        if not benchmark_evidence_bundle:
            benchmark_evidence_bundle = (
                base_payload.get("benchmark_evidence_bundle", {})
                if isinstance(base_payload.get("benchmark_evidence_bundle", {}), dict)
                else {}
            )

        stage_snapshot = (
            result.get("stage_snapshot", {})
            if isinstance(result.get("stage_snapshot", {}), dict)
            else {}
        )
        experiment_state = (
            result.get("experiment_state", {})
            if isinstance(result.get("experiment_state", {}), dict)
            else {}
        )
        stage_loop = (
            result.get("stage_loop", {})
            if isinstance(result.get("stage_loop", {}), dict)
            else {}
        )
        recommended_next_action = str(
            stage_snapshot.get("next_action", "")
            or experiment_state.get("next_recommended_action", "")
            or get_stage_continue_action(normalized_next_stage)
            or ""
        ).strip()
        follow_up_experiment_plan = self._build_stage_boundary_follow_up_plan(
            experiment_id=experiment_id,
            target_stage=normalized_next_stage,
            recommended_next_action=recommended_next_action,
        )
        resume_context = {
            "resume_requested": True,
            "resume_from": experiment_id,
            "requested_stage": normalized_next_stage,
            "sandbox_mode": "new",
            "follow_up_intent": "restart_from_stage_boundary",
            "recommended_next_action": recommended_next_action,
            "state_aware_route": "stage_boundary_restart",
            "stage_loop": deepcopy(stage_loop),
        }

        boundary_execution_input_package = extract_execution_input_package(result)
        if not isinstance(boundary_execution_input_package, dict):
            boundary_execution_input_package = {}
        boundary_execution_input_package = deepcopy(boundary_execution_input_package)
        boundary_execution_input_package["current_stage"] = normalized_next_stage
        boundary_execution_input_package["hypothesis"] = next_stage_hypothesis
        boundary_execution_input_package["domain"] = domain
        boundary_execution_input_package["user_goal"] = user_goal
        boundary_execution_input_package["resume_context"] = deepcopy(resume_context)

        snapshot_stages = (
            deepcopy(base_payload.get("stages", {}))
            if isinstance(base_payload.get("stages", {}), dict)
            else {}
        )
        result_stages = (
            result.get("stages", {})
            if isinstance(result.get("stages", {}), dict)
            else {}
        )
        if isinstance(result_stages, dict):
            for stage_key, stage_value in result_stages.items():
                snapshot_stages[stage_key] = deepcopy(stage_value)

        boundary_result = deepcopy(result)
        boundary_result["experiment_id"] = experiment_id
        boundary_result["hypothesis"] = next_stage_hypothesis
        boundary_result["benchmark_evidence_bundle"] = benchmark_evidence_bundle
        boundary_result["resume_context"] = deepcopy(resume_context)
        boundary_result["stages"] = snapshot_stages
        boundary_result.update(
            build_execution_input_package_mirror(boundary_execution_input_package)
        )
        if isinstance(boundary_result.get("stages", {}).get("execution", {}), dict):
            boundary_result["stages"]["execution"]["current_stage_context"] = {
                **deepcopy(current_stage_context),
                "current_stage": normalized_next_stage,
                "hypothesis": next_stage_hypothesis,
                "entry_hypothesis": next_stage_hypothesis,
                "active_hypothesis": next_stage_hypothesis,
                "resume_context": deepcopy(resume_context),
            }

        final_objective_summary = (
            result.get("final_objective_summary", {})
            if isinstance(result.get("final_objective_summary", {}), dict)
            else {}
        )
        checkpoint_payload = coordinator_module.build_experiment_checkpoint_payload(
            user_goal=user_goal,
            goal=goal,
            hypothesis=next_stage_hypothesis,
            experiment_id=experiment_id,
            domain=domain,
            experiment_results=boundary_result,
            final_objective_summary=final_objective_summary,
        )
        checkpoint_payload["experiment_checkpoint_status"] = "stage_boundary_snapshot"
        checkpoint_payload["stage_boundary_source_stage"] = normalize_stage(current_stage) or str(
            current_stage or ""
        ).strip()
        checkpoint_payload["stage_boundary_target_stage"] = normalized_next_stage
        checkpoint_payload["follow_up_experiment_plan"] = deepcopy(
            follow_up_experiment_plan
        )
        checkpoint_payload["resume_context"] = deepcopy(resume_context)
        checkpoint_payload["benchmark_evidence_bundle"] = deepcopy(
            benchmark_evidence_bundle
        )
        checkpoint_payload["hypothesis"] = next_stage_hypothesis
        checkpoint_payload["stages"] = snapshot_stages
        checkpoint_payload.update(
            build_execution_input_package_mirror(boundary_execution_input_package)
        )
        experiment_entry_snapshot = (
            checkpoint_payload.get("experiment_entry_snapshot", {})
            if isinstance(checkpoint_payload.get("experiment_entry_snapshot", {}), dict)
            else {}
        )
        entry_snapshot_resume_context = (
            deepcopy(experiment_entry_snapshot.get("resume_context", {}))
            if isinstance(experiment_entry_snapshot.get("resume_context", {}), dict)
            else {}
        )
        experiment_entry_snapshot["resume_context"] = {
            **entry_snapshot_resume_context,
            **deepcopy(resume_context),
        }
        experiment_entry_snapshot["follow_up_experiment_plan"] = deepcopy(
            follow_up_experiment_plan
        )
        checkpoint_payload["experiment_entry_snapshot"] = experiment_entry_snapshot

        return checkpoint_store.save_stage_snapshot(
            experiment_id,
            "experiment",
            checkpoint_payload,
            snapshot_label=f"{normalized_next_stage}__boundary_snapshot",
        )

    @staticmethod
    def _should_continue_stage_loop_in_current_stage(
        *,
        current_stage: str,
        next_stage: str,
        transition_candidate: bool,
        host_next_action: str,
        same_stage_repair_allowed: bool = True,
    ) -> bool:
        if not same_stage_repair_allowed:
            return False
        if transition_candidate:
            return False
        normalized_current_stage = normalize_stage(current_stage) or str(
            current_stage or ""
        ).strip()
        normalized_action = str(host_next_action or "").strip()
        if not normalized_current_stage or not normalized_action:
            return False
        normalized_next_stage = normalize_stage(next_stage) or str(next_stage or "").strip()
        allowed_next_stages = {normalized_current_stage}
        if normalized_current_stage in EXPERIMENT_SUBSTAGE_ORDER:
            current_index = EXPERIMENT_SUBSTAGE_ORDER.index(normalized_current_stage)
            if current_index < len(EXPERIMENT_SUBSTAGE_ORDER) - 1:
                allowed_next_stages.add(
                    EXPERIMENT_SUBSTAGE_ORDER[current_index + 1]
                )
            else:
                allowed_next_stages.add("completed")
        if normalized_next_stage and normalized_next_stage not in allowed_next_stages:
            return False
        same_stage_follow_up_actions = {
            "prepare_codex_execution_follow_up",
            "inspect_codex_runtime_failure",
            "repair_codex_execution_contract",
            "repair_stage_artifacts",
            "revise_hypothesis_faithful_implementation",
            get_stage_continue_action(normalized_current_stage, fallback=""),
            get_stage_artifact_repair_action(normalized_current_stage, fallback=""),
            get_stage_targeted_action(normalized_current_stage, fallback=""),
        }
        return normalized_action in {
            action for action in same_stage_follow_up_actions if str(action).strip()
        }

    @staticmethod
    def _inject_stage_loop_context_into_result(
        *,
        result: dict[str, Any],
        stage_loop_summary: dict[str, Any],
    ) -> None:
        if not isinstance(result, dict) or not isinstance(stage_loop_summary, dict):
            return

        context_targets: list[dict[str, Any]] = []
        execution_input_package = extract_execution_input_package(result)
        candidate_contexts = [
            result.get("resume_context", {}),
            (
                execution_input_package.get("resume_context", {})
                if isinstance(execution_input_package.get("resume_context", {}), dict)
                else {}
            ),
            (
                result.get("stages", {}).get("execution", {}).get("current_stage_context", {}).get(
                    "resume_context",
                    {},
                )
                if isinstance(result.get("stages", {}), dict)
                and isinstance(result.get("stages", {}).get("execution", {}), dict)
                and isinstance(
                    result.get("stages", {}).get("execution", {}).get(
                        "current_stage_context",
                        {},
                    ),
                    dict,
                )
                else {}
            ),
        ]
        for context in candidate_contexts:
            if isinstance(context, dict):
                context_targets.append(context)

        for context in context_targets:
            context["stage_loop"] = deepcopy(stage_loop_summary)
            follow_up_context = (
                dict(context.get("follow_up_context", {}))
                if isinstance(context.get("follow_up_context", {}), dict)
                else {}
            )
            follow_up_context["stage_loop"] = deepcopy(stage_loop_summary)
            context["follow_up_context"] = follow_up_context

    def _persist_host_status(
        self,
        *,
        run_id: str,
        status_payload: dict[str, Any],
    ) -> None:
        run_status_path = build_codex_run_host_status_path(
            run_id,
            project_root=self.project_root,
        )
        self._persist_run_json(
            run_status_path,
            status_payload,
            run_id=run_id,
            artifact_scope_id=status_payload.get("artifact_scope_id", ""),
        )
        self._latest_run_status_path = run_status_path

    def _persist_run_summary(
        self,
        *,
        run_id: str,
        results_payload: dict[str, Any],
    ) -> None:
        run_summary_path = build_codex_run_summary_path(
            run_id,
            project_root=self.project_root,
        )
        compact_payload = self._build_persisted_run_summary(results_payload)
        self._persist_run_json(
            run_summary_path,
            compact_payload,
            run_id=run_id,
            artifact_scope_id=results_payload.get("artifact_scope_id", ""),
        )

    def _rehydrate_persisted_terminal_result_from_host_truth(
        self,
        *,
        run_id: str,
        persisted_result: dict[str, Any],
    ) -> dict[str, Any]:
        if not isinstance(persisted_result, dict):
            return persisted_result
        if not run_id or not isinstance(getattr(self, "project_root", None), Path):
            return persisted_result

        result = deepcopy(persisted_result)
        stages = (
            result.get("stages", {})
            if isinstance(result.get("stages", {}), dict)
            else {}
        )
        execution_stage = (
            stages.get("execution", {})
            if isinstance(stages.get("execution", {}), dict)
            else {}
        )
        if not execution_stage:
            execution_stage = {"run_id": run_id}
        stages["execution"] = execution_stage
        result["stages"] = stages

        host_status_path = build_codex_run_host_status_path(
            run_id,
            project_root=self.project_root,
        )
        host_status = self._load_json_file(host_status_path)
        if host_status:
            execution_stage["host_status"] = deepcopy(host_status)
            for field_name in (
                "status",
                "runtime_status",
                "artifact_status",
                "metric_status",
                "current_stage",
                "artifact_scope_id",
                "executor_session_index",
                "executor_attempt_index",
                "executor_session_reused",
            ):
                field_value = host_status.get(field_name)
                if field_value not in (None, "", []):
                    execution_stage[field_name] = field_value

        top_stage_snapshot = (
            result.get("stage_snapshot", {})
            if isinstance(result.get("stage_snapshot", {}), dict)
            else {}
        )
        host_transition_gate = (
            result.get("host_transition_gate", {})
            if isinstance(result.get("host_transition_gate", {}), dict)
            else (
                execution_stage.get("host_transition_gate", {})
                if isinstance(execution_stage.get("host_transition_gate", {}), dict)
                else {}
            )
        )
        current_stage = str(
            host_transition_gate.get("current_stage", "")
            or top_stage_snapshot.get("current_stage", "")
            or execution_stage.get("current_stage", "")
            or ""
        ).strip()
        completed_stage_names = [
            str(record.get("stage_name", "") or "").strip()
            for record in load_stage_material_records(
                run_id=run_id,
                project_root=self.project_root,
            )
            if isinstance(record, dict)
            and str(record.get("stage_name", "") or "").strip() in EXPERIMENT_SUBSTAGE_ORDER
        ]
        if (
            current_stage in EXPERIMENT_SUBSTAGE_ORDER
            and current_stage not in completed_stage_names
        ):
            completed_stage_names.append(current_stage)
        completed_stage_names = list(dict.fromkeys(completed_stage_names))
        if top_stage_snapshot and completed_stage_names:
            top_stage_snapshot["completed_stages"] = completed_stage_names
            raw_stage_status = (
                top_stage_snapshot.get("stage_status", {})
                if isinstance(top_stage_snapshot.get("stage_status", {}), dict)
                else {}
            )
            normalized_stage_status = {
                str(stage_name).strip(): (
                    dict(stage_entry) if isinstance(stage_entry, dict) else {}
                )
                for stage_name, stage_entry in raw_stage_status.items()
                if str(stage_name).strip()
            }
            for stage_name in completed_stage_names:
                stage_entry = (
                    normalized_stage_status.get(stage_name, {})
                    if isinstance(normalized_stage_status.get(stage_name, {}), dict)
                    else {}
                )
                stage_entry["status"] = "completed"
                normalized_stage_status[stage_name] = stage_entry
            if str(top_stage_snapshot.get("next_action", "") or "").strip() == get_stage_continue_action("completed"):
                completed_entry = (
                    normalized_stage_status.get("completed", {})
                    if isinstance(normalized_stage_status.get("completed", {}), dict)
                    else {}
                )
                completed_entry["status"] = "completed"
                normalized_stage_status["completed"] = completed_entry
            top_stage_snapshot["stage_status"] = normalized_stage_status
            result["stage_snapshot"] = top_stage_snapshot

        if top_stage_snapshot and not isinstance(execution_stage.get("stage_snapshot", {}), dict):
            execution_stage["stage_snapshot"] = deepcopy(top_stage_snapshot)
        elif top_stage_snapshot:
            execution_stage["stage_snapshot"] = deepcopy(top_stage_snapshot)

        if host_transition_gate:
            execution_stage["host_transition_gate"] = deepcopy(host_transition_gate)
            result["host_transition_gate"] = deepcopy(host_transition_gate)

        if execution_stage.get("stage_snapshot", {}):
            experiment_state = build_host_experiment_state_from_execution_stage(
                execution_stage
            )
            execution_stage["experiment_state"] = experiment_state
            result["experiment_state"] = experiment_state
            result["stage_snapshot_consistency"] = (
                deepcopy(experiment_state.get("snapshot_summary_consistency", {}))
                if isinstance(experiment_state.get("snapshot_summary_consistency", {}), dict)
                else {}
            )

        return result

    @staticmethod
    def _build_persisted_run_summary(results_payload: dict[str, Any]) -> dict[str, Any]:
        payload = deepcopy(results_payload if isinstance(results_payload, dict) else {})
        execution_stage = (
            payload.get("stages", {}).get("execution", {})
            if isinstance(payload.get("stages", {}), dict)
            and isinstance(payload.get("stages", {}).get("execution", {}), dict)
            else {}
        )
        compact_execution: dict[str, Any] = {}
        if execution_stage:
            reviewer = (
                execution_stage.get("reviewer", {})
                if isinstance(execution_stage.get("reviewer", {}), dict)
                else {}
            )
            compact_execution = {
                "status": execution_stage.get("status", ""),
                "run_id": execution_stage.get("run_id", ""),
                "artifact_scope_id": execution_stage.get("artifact_scope_id", ""),
                "current_stage": execution_stage.get("current_stage", ""),
                "executor_session_index": execution_stage.get("executor_session_index", 0),
                "executor_attempt_index": execution_stage.get("executor_attempt_index", 0),
                "executor_session_reused": bool(
                    execution_stage.get("executor_session_reused", False)
                ),
                "executor_session_container_name": execution_stage.get(
                    "executor_session_container_name",
                    "",
                ),
                "stage_max_revise_rounds": execution_stage.get("stage_max_revise_rounds", 0),
                "stage_review_attempts_used": execution_stage.get(
                    "stage_review_attempts_used",
                    0,
                ),
                "runtime_status": execution_stage.get("runtime_status", ""),
                "artifact_status": execution_stage.get("artifact_status", ""),
                "metric_status": execution_stage.get("metric_status", ""),
                "stage_snapshot": (
                    execution_stage.get("stage_snapshot", {})
                    if isinstance(execution_stage.get("stage_snapshot", {}), dict)
                    else {}
                ),
                "experiment_stage_state": (
                    execution_stage.get("experiment_stage_state", {})
                    if isinstance(execution_stage.get("experiment_stage_state", {}), dict)
                    else {}
                ),
                "artifact_validation": (
                    execution_stage.get("artifact_validation", {})
                    if isinstance(execution_stage.get("artifact_validation", {}), dict)
                    else {}
                ),
                "implementation_review": (
                    execution_stage.get("implementation_review", {})
                    if isinstance(execution_stage.get("implementation_review", {}), dict)
                    else {}
                ),
                "executor_runtime_repair": (
                    execution_stage.get("executor_runtime_repair", {})
                    if isinstance(execution_stage.get("executor_runtime_repair", {}), dict)
                    else {}
                ),
                "dependency_auto_repair": (
                    execution_stage.get("dependency_auto_repair", {})
                    if isinstance(execution_stage.get("dependency_auto_repair", {}), dict)
                    else {}
                ),
                "host_transition_gate": {
                    key: value
                    for key, value in (
                        execution_stage.get("host_transition_gate", {})
                        if isinstance(execution_stage.get("host_transition_gate", {}), dict)
                        else {}
                    ).items()
                    if key in {
                        "current_stage",
                        "candidate_next_stage",
                        "next_action",
                        "stage_transition_candidate",
                        "gate_status",
                        "route_reason",
                        "same_stage_repair_allowed",
                        "artifact_contract_ready",
                        "validator_ready",
                        "implementation_review_gate_status",
                    }
                },
                "reviewer": {
                    "status": reviewer.get("status", ""),
                    "verdict": reviewer.get("verdict", ""),
                    "artifacts": reviewer.get("artifacts", {}),
                    "input_package_json": reviewer.get("input_package_json", ""),
                    "prompt_txt": reviewer.get("prompt_txt", ""),
                    "output_schema_json": reviewer.get("output_schema_json", ""),
                },
                "host_status": execution_stage.get("host_status", {}),
                "artifacts": {
                    key: value
                    for key, value in (
                        execution_stage.get("artifacts", {})
                        if isinstance(execution_stage.get("artifacts", {}), dict)
                        else {}
                    ).items()
                    if key in {
                        "stage_context_json",
                        "stage_handoff_json",
                        "stage_record_json",
                        "transition_gate_snapshot_json",
                        "materials_ledger_json",
                        "experiment_materials_handoff_json",
                        "final_closure_json",
                        "final_output_json",
                        "parsed_output_json",
                        "stdout_txt",
                        "stderr_txt",
                        "events_jsonl",
                        "output_schema_json",
                        "prompt_txt",
                        "artifact_probe_initial_json",
                        "artifact_probe_latest_json",
                        "artifact_validation_summary_json",
                        "resume_policy_json",
                    }
                },
            }
        payload["stages"] = {
            "execution": compact_execution,
            "analysis": (
                payload.get("stages", {}).get("analysis", {})
                if isinstance(payload.get("stages", {}), dict)
                and isinstance(payload.get("stages", {}).get("analysis", {}), dict)
                else {}
            ),
            "performance_report": payload.get("stages", {}).get("performance_report", ""),
        }
        payload["schema_version"] = "codex_run_summary_v2"
        return payload

    @staticmethod
    def _build_active_host_run_timestamp() -> str:
        return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"

    @staticmethod
    def _normalize_active_host_run_pid(value: Any) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _active_host_run_owner_pid_is_live(pid: int) -> bool:
        normalized_pid = max(0, int(pid or 0))
        if normalized_pid <= 0:
            return False
        if normalized_pid == os.getpid():
            return True
        try:
            os.kill(normalized_pid, 0)
        except OSError:
            return False
        return True

    def _build_active_host_run_lock_payload(
        self,
        *,
        run_id: str,
        current_stage: str,
        loop_mode: str,
        existing_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        existing = existing_payload if isinstance(existing_payload, dict) else {}
        now = self._build_active_host_run_timestamp()
        started_at = str(existing.get("started_at", "") or "").strip() or now
        return {
            "schema_version": "codex_active_host_run_v1",
            "lock_status": "active",
            "run_id": str(run_id or "").strip(),
            "owner_pid": os.getpid(),
            "current_stage": self._normalize_requested_stage(current_stage),
            "loop_mode": str(loop_mode or existing.get("loop_mode", "") or "single_stage").strip(),
            "started_at": started_at,
            "heartbeat_at": now,
        }

    def _acquire_active_host_run_lock(
        self,
        *,
        run_id: str,
        current_stage: str,
        loop_mode: str,
    ) -> dict[str, Any]:
        project_root = getattr(self, "project_root", None)
        normalized_run_id = str(run_id or "").strip()
        if not normalized_run_id or not isinstance(project_root, Path):
            return {}
        if not hasattr(self, "_active_host_run_lock_depths"):
            self._active_host_run_lock_depths = {}
        lock_path = build_codex_shared_active_host_run_path(
            normalized_run_id,
            project_root=project_root,
        )
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        existing_payload = self._load_json_file(lock_path)
        owner_pid = self._normalize_active_host_run_pid(
            existing_payload.get("owner_pid", 0)
        )
        if (
            owner_pid > 0
            and owner_pid != os.getpid()
            and self._active_host_run_owner_pid_is_live(owner_pid)
        ):
            owner_stage = str(existing_payload.get("current_stage", "") or "").strip()
            raise RuntimeError(
                "Active host run lock is already held for "
                f"run_id={normalized_run_id} by pid={owner_pid}"
                + (f" at stage={owner_stage}" if owner_stage else "")
            )
        payload = self._build_active_host_run_lock_payload(
            run_id=normalized_run_id,
            current_stage=current_stage,
            loop_mode=loop_mode,
            existing_payload=existing_payload,
        )
        atomic_write_json(lock_path, payload, ensure_ascii=False, indent=2)
        current_depth = int(
            self._active_host_run_lock_depths.get(normalized_run_id, 0) or 0
        )
        self._active_host_run_lock_depths[normalized_run_id] = current_depth + 1
        return payload

    def _refresh_active_host_run_lock(
        self,
        *,
        run_id: str,
        current_stage: str,
    ) -> dict[str, Any]:
        project_root = getattr(self, "project_root", None)
        normalized_run_id = str(run_id or "").strip()
        if not normalized_run_id or not isinstance(project_root, Path):
            return {}
        lock_path = build_codex_shared_active_host_run_path(
            normalized_run_id,
            project_root=project_root,
        )
        existing_payload = self._load_json_file(lock_path)
        owner_pid = self._normalize_active_host_run_pid(
            existing_payload.get("owner_pid", 0)
        )
        if (
            owner_pid > 0
            and owner_pid != os.getpid()
            and self._active_host_run_owner_pid_is_live(owner_pid)
        ):
            owner_stage = str(existing_payload.get("current_stage", "") or "").strip()
            raise RuntimeError(
                "Active host run lock changed ownership for "
                f"run_id={normalized_run_id} to pid={owner_pid}"
                + (f" at stage={owner_stage}" if owner_stage else "")
            )
        payload = self._build_active_host_run_lock_payload(
            run_id=normalized_run_id,
            current_stage=current_stage,
            loop_mode=str(existing_payload.get("loop_mode", "") or "single_stage"),
            existing_payload=existing_payload,
        )
        atomic_write_json(lock_path, payload, ensure_ascii=False, indent=2)
        return payload

    def _release_active_host_run_lock(
        self,
        *,
        run_id: str,
    ) -> None:
        normalized_run_id = str(run_id or "").strip()
        if not normalized_run_id:
            return
        if not hasattr(self, "_active_host_run_lock_depths"):
            self._active_host_run_lock_depths = {}
        current_depth = int(
            self._active_host_run_lock_depths.get(normalized_run_id, 0) or 0
        )
        if current_depth > 1:
            self._active_host_run_lock_depths[normalized_run_id] = current_depth - 1
            return
        self._active_host_run_lock_depths.pop(normalized_run_id, None)
        project_root = getattr(self, "project_root", None)
        if not isinstance(project_root, Path):
            return
        lock_path = build_codex_shared_active_host_run_path(
            normalized_run_id,
            project_root=project_root,
        )
        existing_payload = self._load_json_file(lock_path)
        owner_pid = self._normalize_active_host_run_pid(
            existing_payload.get("owner_pid", 0)
        )
        if owner_pid not in (0, os.getpid()):
            return
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            return

    def _maybe_adopt_completed_executor_attempt_for_resume(
        self,
        *,
        run_id: str,
        current_stage: str,
        resume_policy: dict[str, Any],
        current_executor_session_index: int,
        current_executor_attempt_index: int,
        follow_up_context: Optional[dict[str, Any]],
        output_schema_path: Path,
        destination_final_output_path: Path,
        destination_parsed_output_path: Path,
        destination_stdout_path: Path,
        destination_stderr_path: Path,
        destination_events_path: Path,
    ) -> dict[str, Any]:
        if not isinstance(resume_policy, dict):
            return {}
        if not bool(resume_policy.get("resume_requested", False)):
            return {}
        normalized_follow_up_context = (
            follow_up_context if isinstance(follow_up_context, dict) else {}
        )
        stage_loop_context = (
            normalized_follow_up_context.get("stage_loop_context", {})
            if isinstance(normalized_follow_up_context.get("stage_loop_context", {}), dict)
            else {}
        )
        prior_stage_summary = (
            normalized_follow_up_context.get("prior_stage_summary", {})
            if isinstance(normalized_follow_up_context.get("prior_stage_summary", {}), dict)
            else {}
        )
        if bool(stage_loop_context.get("host_auto_transition", False)) and (
            normalize_stage(prior_stage_summary.get("current_stage", "")) or ""
        ) == (normalize_stage(current_stage) or str(current_stage or "").strip()):
            return {}
        existing_reviewer_rounds = int(
            resume_policy.get("existing_reviewer_rounds", 0) or 0
        )

        host_status_payload = self._load_json_file(
            build_codex_run_host_status_path(
                run_id,
                project_root=self.project_root,
            )
        )
        host_status_completed = str(
            host_status_payload.get("status", "") or ""
        ).strip().lower() == "completed"
        latest_committed_executor_session_index = int(
            host_status_payload.get("executor_session_index", 0) or 0
        ) if host_status_completed else 0
        latest_committed_executor_attempt_index = int(
            host_status_payload.get("executor_attempt_index", 0) or 0
        ) if host_status_completed else 0
        run_root = build_codex_runs_root(project_root=self.project_root) / run_id
        attempt_candidates: list[dict[str, Any]] = []
        stage_executor_root = (
            build_codex_stage_executor_workspace_copy_dir(
                run_id,
                current_stage,
                project_root=self.project_root,
            ).parent
        )
        stage_session_index = max(
            int(host_status_payload.get("executor_session_index", 0) or 0),
            int(current_executor_session_index or 0),
            1,
        )
        if stage_executor_root.exists():
            for attempt_dir in stage_executor_root.iterdir():
                if not attempt_dir.is_dir() or not attempt_dir.name.startswith("attempt_"):
                    continue
                try:
                    source_attempt_index = int(attempt_dir.name.split("_", 1)[1])
                except (TypeError, ValueError):
                    continue
                attempt_candidates.append(
                    {
                        "session_index": stage_session_index,
                        "attempt_index": source_attempt_index,
                        "path": attempt_dir,
                        "layout": "stage",
                    }
                )
        executor_root = run_root / "executor"
        if executor_root.exists():
            for session_dir in executor_root.iterdir():
                if not session_dir.is_dir() or not session_dir.name.startswith("session_"):
                    continue
                try:
                    source_session_index = int(session_dir.name.split("_", 1)[1])
                except (TypeError, ValueError):
                    continue
                for attempt_dir in session_dir.iterdir():
                    if not attempt_dir.is_dir() or not attempt_dir.name.startswith("attempt_"):
                        continue
                    try:
                        source_attempt_index = int(attempt_dir.name.split("_", 1)[1])
                    except (TypeError, ValueError):
                        continue
                    attempt_candidates.append(
                        {
                            "session_index": source_session_index,
                            "attempt_index": source_attempt_index,
                            "path": attempt_dir,
                            "layout": "legacy",
                        }
                    )
        attempt_candidates.sort(
            key=lambda item: (
                int(item["session_index"]),
                int(item["attempt_index"]),
            ),
            reverse=True,
        )

        for source_attempt in attempt_candidates:
            source_session_index = int(source_attempt["session_index"])
            source_attempt_index = int(source_attempt["attempt_index"])
            if source_session_index > current_executor_session_index:
                continue
            if (
                source_session_index == current_executor_session_index
                and source_attempt_index >= current_executor_attempt_index
            ):
                continue
            if source_session_index < latest_committed_executor_session_index:
                continue
            if (
                source_session_index == latest_committed_executor_session_index
                and source_attempt_index <= latest_committed_executor_attempt_index
            ):
                continue
            source_root = Path(source_attempt["path"])
            source_output_dir = source_root / "output"
            source_logs_dir = source_root / "logs"
            source_final_output_path = source_output_dir / "final_message.json"
            source_parsed_output_path = source_output_dir / "parsed_output.json"
            if not source_final_output_path.exists():
                continue
            validation = self.cli_runner.validate_existing_output(
                output_schema_path=output_schema_path,
                final_output_path=source_final_output_path,
                parsed_output_path=destination_parsed_output_path,
            )
            if not bool(validation.get("schema_valid", False)):
                continue
            executor_output_payload = self._load_json_file(destination_parsed_output_path)
            stage_name = normalize_stage(executor_output_payload.get("stage_name"))
            if stage_name and stage_name != current_stage:
                continue

            self._copy_run_artifact_file(
                source_final_output_path,
                destination_final_output_path,
            )
            if source_parsed_output_path.exists():
                self._copy_run_artifact_file(
                    source_parsed_output_path,
                    destination_parsed_output_path,
                )
            self._copy_run_artifact_file(
                source_logs_dir / "stdout.txt",
                destination_stdout_path,
            )
            self._copy_run_artifact_file(
                source_logs_dir / "stderr.txt",
                destination_stderr_path,
            )
            self._copy_run_artifact_file(
                source_logs_dir / "events.jsonl",
                destination_events_path,
            )

            source_stderr_warnings_path = source_logs_dir / "stderr_warnings.txt"
            destination_stderr_warnings_path = destination_stderr_path.with_name(
                "stderr_warnings.txt"
            )
            self._copy_run_artifact_file(
                source_stderr_warnings_path,
                destination_stderr_warnings_path,
            )
            warning_lines = []
            if destination_stderr_warnings_path.exists():
                warning_lines = [
                    str(item).strip()
                    for item in destination_stderr_warnings_path.read_text(
                        encoding="utf-8"
                    ).splitlines()
                    if str(item).strip()
                ]

            orphan_session_container_name = self._build_executor_stage_session_container_name(
                run_id=run_id,
                current_stage=current_stage,
                executor_session_index=source_session_index,
            )
            cleanup = getattr(self.docker_runner, "cleanup_session_container", None)
            if callable(cleanup) and orphan_session_container_name:
                cleanup(container_name=orphan_session_container_name)
            self._clear_persisted_executor_stage_session(
                run_id=run_id,
                current_stage=current_stage,
                executor_session_index=source_session_index,
                container_name=orphan_session_container_name,
            )
            if hasattr(self, "_executor_stage_sessions"):
                self._executor_stage_sessions.pop(
                    self._executor_stage_session_key(
                        run_id=run_id,
                        current_stage=current_stage,
                    ),
                    None,
                )

            return {
                "source_executor_session_index": source_session_index,
                "source_executor_attempt_index": source_attempt_index,
                "docker_result": {
                    "schema_version": "codex_docker_runner_result_v1",
                    "command": [
                        (
                            "adopt_completed_executor_output_from_"
                            + f"session_{source_session_index:02d}_attempt_{source_attempt_index:02d}"
                        )
                    ],
                    "image": str(ExperimentConfig.CODEX_DOCKER_IMAGE or "").strip(),
                    "container_name": orphan_session_container_name,
                    "exit_code": 0,
                    "timed_out": False,
                    "execution_status": "completed",
                    "stdout_path": str(destination_stdout_path),
                    "stderr_path": str(destination_stderr_path),
                    "stderr_warnings_path": (
                        str(destination_stderr_warnings_path)
                        if destination_stderr_warnings_path.exists()
                        else ""
                    ),
                    "stderr_warning_count": len(warning_lines),
                    "nonfatal_warnings": warning_lines,
                    "adopted_from_executor_session_index": source_session_index,
                    "adopted_from_executor_attempt_index": source_attempt_index,
                    "adopted_from_output_dir": str(source_output_dir),
                    "adopted_from_resume": True,
                },
            }
        return {}

    @staticmethod
    def _copy_run_artifact_file(
        source_path: Path,
        destination_path: Path,
    ) -> None:
        if not isinstance(source_path, Path) or not isinstance(destination_path, Path):
            return
        if not source_path.exists() or not source_path.is_file():
            return
        try:
            if source_path.resolve() == destination_path.resolve():
                return
        except OSError:
            pass
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, destination_path)

    def _maybe_resume_terminal_stage_loop_from_persisted_truth(
        self,
        *,
        hypothesis: str,
        domain: str,
        resume_from: Optional[str],
        start_stage: Optional[str],
        loop_mode: str,
        max_iterations: int,
        skip_execution: bool,
    ) -> dict[str, Any]:
        if skip_execution or loop_mode != "host_auto_transition":
            return {}
        if not str(resume_from or "").strip():
            return {}
        project_root = getattr(self, "project_root", None)
        if not isinstance(project_root, Path):
            return {}

        experiment_id = self._resolve_experiment_id(
            resume_from=resume_from,
            domain=domain,
        )
        run_id = self._build_run_id(
            experiment_id,
            self._fingerprint_hypothesis(hypothesis),
        )
        run_summary_path = build_codex_run_summary_path(
            run_id,
            project_root=project_root,
        )
        if not run_summary_path.exists():
            return {}

        try:
            persisted_result = json.loads(run_summary_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        if not isinstance(persisted_result, dict):
            return {}
        persisted_result = self._rehydrate_persisted_terminal_result_from_host_truth(
            run_id=run_id,
            persisted_result=persisted_result,
        )

        transition_view = self._extract_stage_loop_transition_view(persisted_result)
        host_transition_gate = (
            persisted_result.get("host_transition_gate", {})
            if isinstance(persisted_result.get("host_transition_gate", {}), dict)
            else {}
        )
        current_stage = str(transition_view.get("current_stage", "") or "").strip()
        next_stage = str(transition_view.get("next_stage", "") or "").strip()
        if not current_stage or next_stage != "completed":
            return {}

        normalized_start_stage = normalize_stage(start_stage)
        if normalized_start_stage and normalized_start_stage not in {
            current_stage,
            "completed",
        }:
            return {}

        gate_status = str(host_transition_gate.get("gate_status", "") or "").strip().lower()
        missing_required_phase_records = [
            str(item).strip()
            for item in host_transition_gate.get("missing_required_phase_records", [])
            if str(item).strip()
        ] if isinstance(host_transition_gate.get("missing_required_phase_records", []), list) else []
        if gate_status != "ready" or missing_required_phase_records not in ([], ["stage_transition"]):
            return {}

        persisted_result = self._commit_terminal_completed_packaging_if_ready(
            persisted_result
        )
        persisted_result = self._attach_terminal_final_closure_if_ready(
            persisted_result
        )
        committed_transition_view = self._extract_stage_loop_transition_view(
            persisted_result
        )
        execution_stage = (
            persisted_result.get("stages", {}).get("execution", {})
            if isinstance(persisted_result.get("stages", {}), dict)
            and isinstance(persisted_result.get("stages", {}).get("execution", {}), dict)
            else {}
        )

        existing_stage_loop = (
            persisted_result.get("stage_loop", {})
            if isinstance(persisted_result.get("stage_loop", {}), dict)
            else {}
        )
        history = (
            [dict(item) for item in existing_stage_loop.get("history", []) if isinstance(item, dict)]
            if isinstance(existing_stage_loop.get("history", []), list)
            else []
        )
        terminal_history_entry = {
            "iteration": 1,
            "current_stage": current_stage,
            "next_stage": next_stage,
            "transition_candidate": bool(
                committed_transition_view.get("transition_candidate", False)
            ),
            "host_next_action": str(
                committed_transition_view.get("next_action", "") or ""
            ).strip(),
            "experiment_id": str(
                persisted_result.get("experiment_id", "") or ""
            ).strip(),
            "artifact_scope_id": str(
                persisted_result.get("artifact_scope_id", "") or ""
            ).strip(),
            "executor_session_index": int(
                execution_stage.get("executor_session_index", 0) or 0
            ),
            "executor_attempt_index": int(
                execution_stage.get("executor_attempt_index", 0) or 0
            ),
            "executor_session_reused": bool(
                execution_stage.get("executor_session_reused", False)
            ),
        }
        terminal_ready_actions = {
            get_stage_complete_action(current_stage),
            get_stage_continue_action("completed"),
        }
        if not history:
            history = [dict(terminal_history_entry)]
        else:
            last_entry = history[-1] if isinstance(history[-1], dict) else {}
            last_current_stage = normalize_stage(last_entry.get("current_stage")) or str(
                last_entry.get("current_stage", "") or ""
            ).strip()
            last_next_stage = normalize_stage(last_entry.get("next_stage")) or str(
                last_entry.get("next_stage", "") or ""
            ).strip()
            last_action = str(last_entry.get("host_next_action", "") or "").strip()
            if last_current_stage == current_stage and last_next_stage == next_stage:
                terminal_history_entry["iteration"] = int(
                    last_entry.get("iteration", len(history)) or len(history)
                )
                if last_action not in terminal_ready_actions:
                    history[-1] = dict(terminal_history_entry)
            elif last_current_stage != current_stage:
                terminal_history_entry["iteration"] = len(history) + 1
                history.append(dict(terminal_history_entry))

        persisted_result["stage_loop"] = {
            "mode": loop_mode,
            "max_iterations": max_iterations,
            "history": history,
            "stop_reason": "terminal_stage_ready_for_completed_packaging",
            "terminal_stage_ready": True,
            "visited_stages": [
                str(item.get("current_stage", "") or "").strip()
                for item in history
                if str(item.get("current_stage", "") or "").strip()
            ],
        }
        self._inject_stage_loop_context_into_result(
            result=persisted_result,
            stage_loop_summary=persisted_result["stage_loop"],
        )
        self._persist_run_summary(run_id=run_id, results_payload=persisted_result)
        return persisted_result

    @staticmethod
    def _host_transition_checkpoint_context_available(
        result: dict[str, Any],
    ) -> bool:
        if not isinstance(result, dict):
            return False
        execution_stage = (
            result.get("stages", {}).get("execution", {})
            if isinstance(result.get("stages", {}), dict)
            and isinstance(result.get("stages", {}).get("execution", {}), dict)
            else {}
        )
        if not execution_stage:
            return False
        stage_snapshot = (
            result.get("stage_snapshot", {})
            if isinstance(result.get("stage_snapshot", {}), dict)
            else {}
        )
        supervision_state = (
            execution_stage.get("supervision_state", {})
            if isinstance(execution_stage.get("supervision_state", {}), dict)
            else {}
        )
        host_transition_gate = (
            result.get("host_transition_gate", {})
            if isinstance(result.get("host_transition_gate", {}), dict)
            else (
                execution_stage.get("host_transition_gate", {})
                if isinstance(execution_stage.get("host_transition_gate", {}), dict)
                else {}
            )
        )
        return bool(
            stage_snapshot
            and supervision_state
            and host_transition_gate
            and str(execution_stage.get("run_id", "") or "").strip()
        )

    def _commit_host_stage_transition_checkpoint_if_ready(
        self,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        if not isinstance(result, dict):
            return result

        execution_stage = (
            result.get("stages", {}).get("execution", {})
            if isinstance(result.get("stages", {}), dict)
            and isinstance(result.get("stages", {}).get("execution", {}), dict)
            else {}
        )
        if not execution_stage:
            return result

        stage_snapshot = (
            result.get("stage_snapshot", {})
            if isinstance(result.get("stage_snapshot", {}), dict)
            else {}
        )
        supervision_state = (
            execution_stage.get("supervision_state", {})
            if isinstance(execution_stage.get("supervision_state", {}), dict)
            else {}
        )
        host_transition_gate = (
            result.get("host_transition_gate", {})
            if isinstance(result.get("host_transition_gate", {}), dict)
            else (
                execution_stage.get("host_transition_gate", {})
                if isinstance(execution_stage.get("host_transition_gate", {}), dict)
                else {}
            )
        )
        if not stage_snapshot or not supervision_state or not host_transition_gate:
            return result

        current_stage = str(
            host_transition_gate.get("current_stage", "")
            or stage_snapshot.get("current_stage", "")
            or ""
        ).strip()
        candidate_next_stage = str(
            host_transition_gate.get("candidate_next_stage", "")
            or stage_snapshot.get("candidate_next_stage", "")
            or ""
        ).strip()
        gate_status = str(host_transition_gate.get("gate_status", "") or "").strip().lower()
        stage_transition_candidate = bool(
            host_transition_gate.get("stage_transition_candidate", False)
        )
        missing_required_phase_records = [
            str(item).strip()
            for item in host_transition_gate.get("missing_required_phase_records", [])
            if str(item).strip()
        ] if isinstance(host_transition_gate.get("missing_required_phase_records", []), list) else []
        if (
            not current_stage
            or not candidate_next_stage
            or candidate_next_stage == "completed"
            or candidate_next_stage not in EXPERIMENT_SUBSTAGE_ORDER
            or gate_status != "ready"
            or not stage_transition_candidate
            or missing_required_phase_records not in ([], ["stage_transition"])
        ):
            return result

        round_idx = max(
            1,
            int(
                execution_stage.get(
                    "reviewer_round_index",
                    execution_stage.get("executor_attempt_index", 1),
                )
                or 1
            ),
        )
        if not SupervisionEngine.stage_phase_recorded(
            supervision_state,
            stage_name=current_stage,
            phase_name="stage_transition",
        ):
            SupervisionEngine.transition_phase(
                supervision_state,
                phase="stage_transition",
                round_idx=round_idx,
                reason="host_stage_transition_checkpoint_committed",
                stage_name=current_stage,
            )

        transitioned_stage_snapshot = ExperimentStateMachine.apply_supervision_decision(
            deepcopy(stage_snapshot),
            {
                "allow_stage_exit": True,
                "allow_paper_entry": False,
                "current_stage": current_stage,
                "next_stage": candidate_next_stage,
                "next_action": get_stage_continue_action(candidate_next_stage),
            },
        )
        next_stage_runtime_config = build_stage_runtime_config(candidate_next_stage)
        next_required_artifact_keys = tuple(
            str(item).strip()
            for item in next_stage_runtime_config.get("artifact_schema", {}).get(
                "required_artifact_keys",
                (),
            )
            if str(item).strip()
        )
        empty_artifact_probe = ArtifactValidator.normalize_artifact_probe_payload(
            ArtifactValidator.build_empty_artifact_probe(
                required_artifacts=next_required_artifact_keys,
            )
        )

        checkpoint_execution_stage = deepcopy(execution_stage)
        checkpoint_execution_stage["current_stage"] = candidate_next_stage
        checkpoint_execution_stage["status"] = "pending"
        checkpoint_execution_stage["runtime_status"] = "pending"
        checkpoint_execution_stage["artifact_status"] = "pending"
        checkpoint_execution_stage["metric_status"] = "pending"
        checkpoint_execution_stage["artifact_probe"] = empty_artifact_probe
        checkpoint_execution_stage["artifact_validation"] = {
            "ready": False,
            "missing": list(next_required_artifact_keys),
            "invalid": [],
            "schema_errors": [],
            "metrics_nonempty": False,
        }
        checkpoint_execution_stage["implementation_review"] = {}
        checkpoint_execution_stage["reviewer"] = {
            "status": "pending",
            "verdict": "",
            "output_payload": {},
            "artifacts": {},
        }
        checkpoint_execution_stage["failure_taxonomy"] = {
            "schema_version": "codex_failure_taxonomy_v1",
            "provider": "codex",
            "current_stage": candidate_next_stage,
            "status_bucket": "pending",
            "has_failure": False,
            "failure_type": "",
            "failure_stage": "",
            "failure_reason": "",
            "host_next_action": get_stage_continue_action(candidate_next_stage),
            "summary": (
                "Host committed the "
                f"{current_stage} -> {candidate_next_stage} transition checkpoint "
                "before launching the next executor stage."
            ),
            "blocking_issues": [],
            "missing_artifacts": list(next_required_artifact_keys),
            "invalid_artifacts": [],
            "runtime_status": "pending",
            "cli_execution_status": "pending",
            "artifact_probe_ready": False,
            "artifact_validation_ready": False,
        }
        checkpoint_execution_stage["stage_snapshot"] = transitioned_stage_snapshot
        checkpoint_execution_stage["experiment_stage_state"] = transitioned_stage_snapshot
        checkpoint_execution_stage["supervision_state"] = supervision_state

        experiment_state = build_host_experiment_state_from_execution_stage(
            checkpoint_execution_stage
        )
        refreshed_host_transition_gate = (
            experiment_state.get("host_transition_gate", {})
            if isinstance(experiment_state.get("host_transition_gate", {}), dict)
            else {}
        )
        checkpoint_execution_stage["experiment_state"] = experiment_state
        checkpoint_execution_stage["host_transition_gate"] = dict(
            refreshed_host_transition_gate
        )

        host_status = (
            checkpoint_execution_stage.get("host_status", {})
            if isinstance(checkpoint_execution_stage.get("host_status", {}), dict)
            else {}
        )
        if host_status:
            host_status["current_stage"] = candidate_next_stage
            host_status["status"] = "pending"
            host_status["runtime_status"] = "pending"
            host_status["artifact_status"] = "pending"
            host_status["artifact_probe_status"] = "not_ready"
            host_status["artifact_validation_status"] = "not_ready"
            host_status["metric_status"] = "pending"
            host_status["reviewer_status"] = "pending"
            host_status["reviewer_verdict"] = ""
            host_status["implementation_review_gate_status"] = ""
            host_status["implementation_review_verdict"] = ""
            host_status["host_next_action"] = str(
                transitioned_stage_snapshot.get("next_action", "")
                or experiment_state.get("next_recommended_action", "")
                or get_stage_continue_action(candidate_next_stage)
                or ""
            ).strip()
            host_status["host_transition_gate_status"] = str(
                refreshed_host_transition_gate.get("gate_status", "") or ""
            ).strip()
            host_status["executor_session_reused"] = False
            host_status["executor_session_container_name"] = ""
            host_status["observable_container_name"] = ""
            host_status["checkpoint_transition_source_stage"] = current_stage
            host_status["checkpoint_transition_target_stage"] = candidate_next_stage
        checkpoint_execution_stage["host_status"] = host_status

        result["stages"]["execution"] = checkpoint_execution_stage
        result["stage_snapshot"] = dict(transitioned_stage_snapshot)
        result["experiment_state"] = experiment_state
        result["host_transition_gate"] = dict(refreshed_host_transition_gate)
        result["stage_snapshot_consistency"] = dict(
            experiment_state.get("snapshot_summary_consistency", {})
            if isinstance(experiment_state.get("snapshot_summary_consistency", {}), dict)
            else {}
        )

        run_id = str(checkpoint_execution_stage.get("run_id", "") or "").strip()
        if run_id and host_status:
            committed_source_stage_gate = {
                **dict(host_transition_gate),
                "current_stage": current_stage,
                "candidate_next_stage": candidate_next_stage,
                "next_action": str(
                    host_transition_gate.get("next_action", "")
                    or get_stage_continue_action(candidate_next_stage)
                    or ""
                ).strip(),
                "gate_status": "ready",
                "stage_transition_candidate": True,
                "route_reason": str(
                    host_transition_gate.get("route_reason", "") or "stage_transition_candidate"
                ).strip(),
                "stage_transition_committed": True,
                "source_stage": current_stage,
                "target_stage": candidate_next_stage,
            }
            self._persist_stage_transition_material_commit(
                run_id=run_id,
                current_stage=current_stage,
                next_stage=candidate_next_stage,
                artifact_scope_id=str(
                    checkpoint_execution_stage.get("artifact_scope_id", "")
                    or result.get("artifact_scope_id", "")
                    or ""
                ).strip(),
                host_transition_gate=committed_source_stage_gate,
                execution_stage=execution_stage,
            )
            self._persist_stage_boundary_resume_snapshot(
                result=result,
                current_stage=current_stage,
                next_stage=candidate_next_stage,
            )
            self._persist_host_status(run_id=run_id, status_payload=host_status)
            self._persist_run_summary(run_id=run_id, results_payload=result)
        return result

    def _attach_terminal_final_closure_if_ready(
        self,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        if not isinstance(result, dict):
            return result
        existing_handoff = (
            result.get("experiment_materials_handoff", {})
            if isinstance(result.get("experiment_materials_handoff", {}), dict)
            else {}
        )
        existing_final_closure = (
            result.get("final_closure", {})
            if isinstance(result.get("final_closure", {}), dict)
            else {}
        )
        if (
            existing_handoff
            and str(existing_handoff.get("schema_version", "") or "").strip()
            == "experiment_materials_handoff_v1"
            and existing_final_closure
            and str(existing_final_closure.get("schema_version", "") or "").strip()
            == "paper_ready_final_closure_v1"
        ):
            return result

        stage_loop = (
            result.get("stage_loop", {})
            if isinstance(result.get("stage_loop", {}), dict)
            else {}
        )
        if not bool(stage_loop.get("terminal_stage_ready", False)):
            return result

        execution_stage = (
            result.get("stages", {}).get("execution", {})
            if isinstance(result.get("stages", {}), dict)
            and isinstance(result.get("stages", {}).get("execution", {}), dict)
            else {}
        )
        if not execution_stage:
            return result

        run_id = str(execution_stage.get("run_id", "") or "").strip()
        artifact_scope_id = str(result.get("artifact_scope_id", "") or "").strip()
        experiment_id = str(result.get("experiment_id", "") or "").strip()
        project_root = getattr(self, "project_root", None)
        if not run_id or not artifact_scope_id or not isinstance(project_root, Path):
            return result

        materials_handoff = build_experiment_materials_handoff(
            hypothesis=str(result.get("hypothesis", "") or "").strip(),
            experiment_id=experiment_id,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
            project_root=project_root,
            experiment_results=result,
        )
        if not materials_handoff:
            return result
        final_closure = build_final_closure_from_materials_handoff(materials_handoff)
        if not final_closure:
            return result

        materials_handoff_path = build_codex_shared_experiment_materials_handoff_path(
            run_id,
            project_root=project_root,
        )
        final_closure_path = build_codex_shared_final_closure_path(
            run_id,
            project_root=project_root,
        )
        artifact_path_index = (
            final_closure.get("artifact_path_index", {})
            if isinstance(final_closure.get("artifact_path_index", {}), dict)
            else {}
        )
        host_run_index = (
            artifact_path_index.get("host_run", {})
            if isinstance(artifact_path_index.get("host_run", {}), dict)
            else {}
        )
        host_run_index["final_closure_json"] = str(final_closure_path)
        host_run_index["experiment_materials_handoff_json"] = str(materials_handoff_path)
        host_run_index["materials_handoff_json"] = str(materials_handoff_path)
        artifact_path_index["host_run"] = host_run_index
        final_closure["artifact_path_index"] = artifact_path_index
        materials_handoff["artifact_path_index"] = artifact_path_index
        atomic_write_json(
            materials_handoff_path,
            materials_handoff,
            ensure_ascii=False,
            indent=2,
        )
        atomic_write_json(final_closure_path, final_closure, ensure_ascii=False, indent=2)

        execution_stage["experiment_materials_handoff"] = materials_handoff
        execution_stage["final_closure"] = final_closure
        result["experiment_materials_handoff"] = materials_handoff
        result["final_closure"] = final_closure
        return result

    def _commit_terminal_completed_packaging_if_ready(
        self,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        if not isinstance(result, dict):
            return result

        execution_stage = (
            result.get("stages", {}).get("execution", {})
            if isinstance(result.get("stages", {}), dict)
            and isinstance(result.get("stages", {}).get("execution", {}), dict)
            else {}
        )
        if not execution_stage:
            return result

        stage_snapshot = (
            result.get("stage_snapshot", {})
            if isinstance(result.get("stage_snapshot", {}), dict)
            else {}
        )
        supervision_state = (
            execution_stage.get("supervision_state", {})
            if isinstance(execution_stage.get("supervision_state", {}), dict)
            else {}
        )
        host_transition_gate = (
            result.get("host_transition_gate", {})
            if isinstance(result.get("host_transition_gate", {}), dict)
            else (
                execution_stage.get("host_transition_gate", {})
                if isinstance(execution_stage.get("host_transition_gate", {}), dict)
                else {}
            )
        )
        if not stage_snapshot or not supervision_state or not host_transition_gate:
            return result

        current_stage = str(
            host_transition_gate.get("current_stage", "")
            or stage_snapshot.get("current_stage", "")
            or ""
        ).strip()
        candidate_next_stage = str(
            host_transition_gate.get("candidate_next_stage", "")
            or stage_snapshot.get("candidate_next_stage", "")
            or ""
        ).strip()
        gate_status = str(host_transition_gate.get("gate_status", "") or "").strip().lower()
        stage_transition_candidate = bool(
            host_transition_gate.get("stage_transition_candidate", False)
        )
        missing_required_phase_records = [
            str(item).strip()
            for item in host_transition_gate.get("missing_required_phase_records", [])
            if str(item).strip()
        ] if isinstance(host_transition_gate.get("missing_required_phase_records", []), list) else []
        if (
            not current_stage
            or candidate_next_stage != "completed"
            or gate_status != "ready"
            or not stage_transition_candidate
            or missing_required_phase_records not in ([], ["stage_transition"])
        ):
            return result

        round_idx = max(
            1,
            int(
                execution_stage.get(
                    "reviewer_round_index",
                    execution_stage.get("executor_attempt_index", 1),
                )
                or 1
            ),
        )
        if not SupervisionEngine.stage_phase_recorded(
            supervision_state,
            stage_name=current_stage,
            phase_name="stage_transition",
        ):
            SupervisionEngine.transition_phase(
                supervision_state,
                phase="stage_transition",
                round_idx=round_idx,
                reason="host_completed_packaging_committed",
                stage_name=current_stage,
            )

        transitioned_stage_snapshot = ExperimentStateMachine.apply_supervision_decision(
            deepcopy(stage_snapshot),
            {
                "allow_stage_exit": True,
                "allow_paper_entry": False,
                "current_stage": current_stage,
                "next_stage": "completed",
                "next_action": str(
                    host_transition_gate.get("next_action", "")
                    or stage_snapshot.get("next_action", "")
                    or get_stage_complete_action(current_stage)
                    or ""
                ).strip(),
            },
        )
        run_id = str(execution_stage.get("run_id", "") or "").strip()
        if run_id and isinstance(getattr(self, "project_root", None), Path):
            persisted_stage_records = load_stage_material_records(
                run_id=run_id,
                project_root=self.project_root,
            )
            completed_stage_names = [
                str(record.get("stage_name", "") or "").strip()
                for record in persisted_stage_records
                if isinstance(record, dict)
                and str(record.get("stage_name", "") or "").strip() in EXPERIMENT_SUBSTAGE_ORDER
            ]
            if current_stage and current_stage not in completed_stage_names:
                completed_stage_names.append(current_stage)
            completed_stage_names = list(dict.fromkeys(completed_stage_names))
            if completed_stage_names:
                transitioned_stage_snapshot["completed_stages"] = completed_stage_names
                raw_stage_status = (
                    transitioned_stage_snapshot.get("stage_status", {})
                    if isinstance(transitioned_stage_snapshot.get("stage_status", {}), dict)
                    else {}
                )
                normalized_stage_status = {
                    str(stage_name).strip(): (
                        dict(stage_entry)
                        if isinstance(stage_entry, dict)
                        else {}
                    )
                    for stage_name, stage_entry in raw_stage_status.items()
                    if str(stage_name).strip()
                }
                for stage_name in completed_stage_names:
                    stage_entry = (
                        normalized_stage_status.get(stage_name, {})
                        if isinstance(normalized_stage_status.get(stage_name, {}), dict)
                        else {}
                    )
                    stage_entry["status"] = "completed"
                    normalized_stage_status[stage_name] = stage_entry
                completed_entry = (
                    normalized_stage_status.get("completed", {})
                    if isinstance(normalized_stage_status.get("completed", {}), dict)
                    else {}
                )
                completed_entry["status"] = "completed"
                normalized_stage_status["completed"] = completed_entry
                transitioned_stage_snapshot["stage_status"] = normalized_stage_status

        execution_stage["supervision_state"] = supervision_state
        execution_stage["stage_snapshot"] = transitioned_stage_snapshot
        execution_stage["experiment_stage_state"] = transitioned_stage_snapshot

        experiment_state = build_host_experiment_state_from_execution_stage(
            execution_stage
        )
        host_transition_gate = (
            experiment_state.get("host_transition_gate", {})
            if isinstance(experiment_state.get("host_transition_gate", {}), dict)
            else {}
        )
        execution_stage["experiment_state"] = experiment_state
        execution_stage["host_transition_gate"] = dict(host_transition_gate)

        result["stage_snapshot"] = dict(transitioned_stage_snapshot)
        result["experiment_state"] = experiment_state
        result["host_transition_gate"] = dict(host_transition_gate)
        result["stage_snapshot_consistency"] = dict(
            experiment_state.get("snapshot_summary_consistency", {})
            if isinstance(experiment_state.get("snapshot_summary_consistency", {}), dict)
            else {}
        )

        host_status = (
            execution_stage.get("host_status", {})
            if isinstance(execution_stage.get("host_status", {}), dict)
            else {}
        )
        if host_status:
            host_status["host_next_action"] = str(
                transitioned_stage_snapshot.get("next_action", "")
                or experiment_state.get("next_recommended_action", "")
                or ""
            ).strip()
            host_status["host_transition_gate_status"] = str(
                host_transition_gate.get("gate_status", "") or ""
            ).strip()
            execution_stage["host_status"] = host_status
            run_id = str(execution_stage.get("run_id", "") or "").strip()
            if run_id:
                self._persist_host_status(run_id=run_id, status_payload=host_status)

        return result

    def inspect_session_strategy(
        self,
        *,
        hypothesis: str,
        domain: str = "protein_structure",
        resume_from: Optional[str] = None,
    ) -> dict[str, Any]:
        experiment_id = self._resolve_experiment_id(
            resume_from=resume_from,
            domain=domain,
        )
        hypothesis_fingerprint = self._fingerprint_hypothesis(hypothesis)
        run_id = self._build_run_id(experiment_id, hypothesis_fingerprint)
        artifact_scope_id = build_artifact_scope_id(
            experiment_id,
            hypothesis_fingerprint,
        )
        resume_policy = self._build_resume_policy(
            experiment_id=experiment_id,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
            requested_stage="stage1_basic_validation",
            hypothesis=hypothesis,
            domain=domain,
            resume_from=resume_from,
            sandbox_mode="auto",
        )
        return {
            "selected_mode": "new",
            "reuse_available": False,
            "force_new_required": True,
            "active_session": {},
            "strategy_reason": "codex_fresh_container_required",
            "resume_policy": resume_policy,
            "host_status_index_path": self.get_host_status_index_path(),
        }

    def _persist_run_json(
        self,
        path: Any,
        payload: Any,
        *,
        run_id: str,
        artifact_scope_id: str,
    ) -> None:
        target = assert_persistent_write_path_allowed(
            path,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
            project_root=self.project_root,
        )
        atomic_write_json(target, payload)

    def _persist_run_text(
        self,
        path: Any,
        text: str,
        *,
        run_id: str,
        artifact_scope_id: str,
    ) -> None:
        target = assert_persistent_write_path_allowed(
            path,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
            project_root=self.project_root,
        )
        atomic_write_text(target, text, encoding="utf-8")

    def _preseed_stage1_validator_template_if_missing(
        self,
        *,
        current_stage: str,
        stage_runtime_config: dict[str, Any],
        run_id: str,
        artifact_scope_id: str,
    ) -> str:
        normalized_stage = str(current_stage or "").strip()
        if normalized_stage != "stage1_basic_validation":
            return ""
        artifact_schema = (
            stage_runtime_config.get("artifact_schema", {})
            if isinstance(stage_runtime_config.get("artifact_schema", {}), dict)
            else {}
        )
        validator_script_container_path = str(
            artifact_schema.get("validator_script_path", "") or ""
        ).strip()
        if not validator_script_container_path:
            return ""
        validator_script_host_path = CodexDockerRunner.container_path_to_host_path(
            validator_script_container_path,
            project_root=self.project_root,
        )
        target = assert_persistent_write_path_allowed(
            validator_script_host_path,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
            project_root=self.project_root,
        )
        try:
            if target.exists() and target.read_text(encoding="utf-8").strip():
                return str(target)
        except OSError:
            pass
        atomic_write_text(
            target,
            build_stage_validator_script_text(
                normalized_stage,
                artifact_scope_id=artifact_scope_id,
            ),
            encoding="utf-8",
            newline="\n",
        )
        return str(target)

    def _preseed_runtime_fingerprint_scaffold_if_missing(
        self,
        *,
        current_stage: str,
        stage_runtime_config: dict[str, Any],
        run_id: str,
        artifact_scope_id: str,
    ) -> str:
        runtime_fingerprint_contract = (
            stage_runtime_config.get("runtime_fingerprint_contract", {})
            if isinstance(stage_runtime_config.get("runtime_fingerprint_contract", {}), dict)
            else {}
        )
        runtime_fingerprint_container_path = str(
            runtime_fingerprint_contract.get("runtime_fingerprint_path", "") or ""
        ).strip()
        if not runtime_fingerprint_container_path:
            return ""
        runtime_fingerprint_host_path = CodexDockerRunner.container_path_to_host_path(
            runtime_fingerprint_container_path,
            project_root=self.project_root,
        )
        target = assert_persistent_write_path_allowed(
            runtime_fingerprint_host_path,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
            project_root=self.project_root,
        )
        try:
            if target.exists() and target.read_text(encoding="utf-8").strip():
                return str(target)
        except OSError:
            pass
        atomic_write_json(
            target,
            build_runtime_fingerprint_scaffold(
                current_stage=current_stage,
                artifact_scope_id=artifact_scope_id,
            ),
            sort_keys=True,
        )
        return str(target)

    def _normalize_runtime_fingerprint_for_execution(
        self,
        *,
        current_stage: str,
        stage_runtime_config: dict[str, Any],
        artifact_scope_id: str,
        run_id: str,
        executor_output_payload: dict[str, Any],
        artifact_layout: dict[str, Any],
        host_artifact_paths: dict[str, str],
    ) -> dict[str, Any]:
        runtime_fingerprint_contract = (
            stage_runtime_config.get("runtime_fingerprint_contract", {})
            if isinstance(stage_runtime_config.get("runtime_fingerprint_contract", {}), dict)
            else {}
        )
        runtime_fingerprint_container_path = str(
            runtime_fingerprint_contract.get("runtime_fingerprint_path", "") or ""
        ).strip()
        if not runtime_fingerprint_container_path:
            return {}
        runtime_fingerprint_host_path = CodexDockerRunner.container_path_to_host_path(
            runtime_fingerprint_container_path,
            project_root=self.project_root,
        )
        target = assert_persistent_write_path_allowed(
            runtime_fingerprint_host_path,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
            project_root=self.project_root,
        )
        candidate_payload = self._load_json_file(target)
        normalized_payload = normalize_runtime_fingerprint(
            current_stage=current_stage,
            artifact_scope_id=artifact_scope_id,
            candidate_payload=candidate_payload,
            executor_output_payload=executor_output_payload,
            run_manifest_payload=self._load_json_file(
                host_artifact_paths.get("run_manifest_json", "")
            ),
            dataset_manifest_payload=self._load_json_file(
                host_artifact_paths.get("dataset_manifest_json", "")
            ),
            artifact_layout=artifact_layout,
        )
        atomic_write_json(target, normalized_payload, sort_keys=True)
        return normalized_payload

    def _copy_schema_to_run_path(
        self,
        *,
        source_path: Path,
        destination_path: Path,
        run_id: str,
        artifact_scope_id: str,
    ) -> None:
        load_json_schema(source_path)
        self._persist_run_text(
            destination_path,
            source_path.read_text(encoding="utf-8"),
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )

    @staticmethod
    def _extract_prior_stage_summary(
        follow_up_context: Optional[dict[str, Any]],
    ) -> dict[str, Any]:
        payload = follow_up_context if isinstance(follow_up_context, dict) else {}
        prior_stage_summary = payload.get("prior_stage_summary", {})
        if isinstance(prior_stage_summary, dict):
            return prior_stage_summary
        return {}

    @staticmethod
    def _build_previous_stage_state_for_requested_stage(
        *,
        current_stage: str,
        follow_up_context: Optional[dict[str, Any]],
    ) -> dict[str, Any]:
        normalized_current_stage = normalize_stage(current_stage) or str(
            current_stage or ""
        ).strip()
        payload = follow_up_context if isinstance(follow_up_context, dict) else {}
        prior_stage_summary = (
            payload.get("prior_stage_summary", {})
            if isinstance(payload.get("prior_stage_summary", {}), dict)
            else {}
        )
        prior_experiment_state = (
            prior_stage_summary.get("experiment_state", {})
            if isinstance(prior_stage_summary.get("experiment_state", {}), dict)
            else {}
        )
        prior_stage_snapshot = (
            prior_stage_summary.get("stage_snapshot", {})
            if isinstance(prior_stage_summary.get("stage_snapshot", {}), dict)
            else {}
        )

        completed_stages: list[str] = []
        for source in (
            prior_experiment_state.get("completed_stages", []),
            prior_stage_snapshot.get("completed_stages", []),
        ):
            if not isinstance(source, list):
                continue
            for item in source:
                normalized = normalize_stage(item)
                if normalized and normalized != normalized_current_stage and normalized not in completed_stages:
                    completed_stages.append(normalized)

        stage_loop = (
            payload.get("stage_loop", {})
            if isinstance(payload.get("stage_loop", {}), dict)
            else {}
        )
        history = (
            stage_loop.get("history", [])
            if isinstance(stage_loop.get("history", []), list)
            else []
        )
        for item in history:
            if not isinstance(item, dict):
                continue
            normalized = normalize_stage(item.get("current_stage"))
            if normalized and normalized != normalized_current_stage and normalized not in completed_stages:
                completed_stages.append(normalized)

        stage_loop_context = (
            payload.get("stage_loop_context", {})
            if isinstance(payload.get("stage_loop_context", {}), dict)
            else {}
        )
        if bool(stage_loop_context.get("host_auto_transition", False)):
            previous_stage = normalize_stage(
                stage_loop_context.get("previous_stage", "")
                or prior_stage_summary.get("current_stage", "")
                or prior_stage_snapshot.get("current_stage", "")
                or prior_experiment_state.get("current_stage", "")
            )
            if (
                previous_stage
                and previous_stage != normalized_current_stage
                and previous_stage not in completed_stages
            ):
                completed_stages.append(previous_stage)

        return {
            "current_stage": normalized_current_stage,
            "requested_stage": normalized_current_stage,
            "completed_stages": completed_stages,
        }

    @staticmethod
    def _resolve_stage_review_attempt(
        *,
        current_stage: str,
        reviewer_round_index: int,
        follow_up_context: Optional[dict[str, Any]],
    ) -> int:
        normalized_current_stage = normalize_stage(current_stage) or str(
            current_stage or ""
        ).strip()
        fallback_attempt = max(1, int(reviewer_round_index or 1))
        payload = follow_up_context if isinstance(follow_up_context, dict) else {}
        prior_stage_summary = (
            payload.get("prior_stage_summary", {})
            if isinstance(payload.get("prior_stage_summary", {}), dict)
            else {}
        )
        prior_stage = normalize_stage(prior_stage_summary.get("current_stage", "")) or str(
            prior_stage_summary.get("current_stage", "") or ""
        ).strip()
        if not normalized_current_stage or prior_stage != normalized_current_stage:
            return 1 if normalized_current_stage else fallback_attempt
        prior_implementation_review = (
            prior_stage_summary.get("implementation_review", {})
            if isinstance(prior_stage_summary.get("implementation_review", {}), dict)
            else {}
        )
        try:
            prior_attempt = int(prior_implementation_review.get("review_attempt", 0) or 0)
        except (TypeError, ValueError):
            prior_attempt = 0
        return max(1, prior_attempt + 1) if prior_attempt > 0 else 1

    def _build_current_stage_context(
        self,
        *,
        run_id: str,
        experiment_id: str,
        hypothesis: str,
        domain: str,
        user_goal: str,
        artifact_scope_id: str,
        current_stage: str,
        objective_context: dict[str, Any],
        resume_context: dict[str, Any],
        resume_policy: dict[str, Any],
        resolved_execution_mode: str,
        requested_sandbox: str,
        resolved_sandbox: str,
        sandbox_resolution_reason: str,
        gpu_mode: str,
        stage_policy: Optional[dict[str, Any]],
        stage_runtime_config: dict[str, Any],
        validation_design_review: dict[str, Any],
        validation_design_review_path: str = "",
    ) -> dict[str, Any]:
        dataset_access_policy = build_stage1_dataset_access_policy(
            project_root=self.project_root
        )
        stage1_dataset_slice_plan = (
            build_stage1_dataset_slice_plan(
                domain=domain,
                benchmark_evidence_bundle=None,
                project_root=self.project_root,
            )
            if current_stage == "stage1_basic_validation"
            else {}
        )
        runtime_fingerprint_contract = (
            stage_runtime_config.get("runtime_fingerprint_contract", {})
            if isinstance(stage_runtime_config.get("runtime_fingerprint_contract", {}), dict)
            else {}
        )
        return {
            "schema_version": "codex_current_stage_context_v1",
            "run_id": run_id,
            "experiment_id": experiment_id,
            "hypothesis": hypothesis,
            "entry_hypothesis": hypothesis,
            "active_hypothesis": hypothesis,
            "domain": domain,
            "user_goal": user_goal,
            "artifact_scope_id": artifact_scope_id,
            "current_stage": current_stage,
            "objective_context": objective_context,
            "resume_context": resume_context,
            "resume_policy": resume_policy,
            "resolved_execution_mode": resolved_execution_mode,
            "requested_sandbox": requested_sandbox,
            "resolved_sandbox": resolved_sandbox,
            "sandbox_resolution_reason": sandbox_resolution_reason,
            "gpu_mode": self._normalize_gpu_mode(gpu_mode),
            "stage_policy": stage_policy if isinstance(stage_policy, dict) else {},
            "stage_runtime_config": stage_runtime_config,
            "source_of_truth_order": list(
                validation_design_review.get("source_of_truth_order", [])
            )
            if isinstance(validation_design_review.get("source_of_truth_order", []), list)
            else [],
            "validation_design_review": (
                deepcopy(validation_design_review)
                if isinstance(validation_design_review, dict)
                else {}
            ),
            "validation_design_review_summary": summarize_validation_design_review(
                validation_design_review
            ),
            "validation_design_review_json": str(validation_design_review_path or "").strip(),
            "runtime_fingerprint_contract": (
                deepcopy(runtime_fingerprint_contract)
                if isinstance(runtime_fingerprint_contract, dict)
                else {}
            ),
            "runtime_fingerprint_json": str(
                runtime_fingerprint_contract.get("runtime_fingerprint_path", "") or ""
            ).strip(),
            "external_retrieval_allowed": False,
            "restricted_dataset_network_allowed": bool(
                dataset_access_policy.get("restricted_dataset_network_allowed", False)
            ),
            "restricted_model_network_allowed": bool(
                dataset_access_policy.get("restricted_model_network_allowed", False)
            ),
            "public_pretrained_backbone_cache_root": str(
                dataset_access_policy.get("public_pretrained_backbone_cache_root", "")
                or ""
            ).strip(),
            "allowed_public_pretrained_backbone_model_ids": [
                str(item).strip()
                for item in dataset_access_policy.get(
                    "allowed_public_pretrained_backbone_model_ids",
                    [],
                )
                if str(item).strip()
            ],
            "dataset_access_policy": dataset_access_policy,
            "stage1_dataset_slice_plan": stage1_dataset_slice_plan,
            "persistent_write_roots": {
                "results_scope_root": f"/workspace/project/results/{artifact_scope_id}",
                "codex_run_root": (
                    f"/workspace/project/experiment_results/codex_runs/{run_id}"
                ),
                "ai4s_datasets_root": "/workspace/project/ai4s_datasets",
            },
            "dataset_registry": {
                "dataset_root": "/workspace/project/ai4s_datasets",
                "dataset_catalog_path": str(
                    self.docker_runner.host_path_to_container_path(
                        build_ai4s_dataset_catalog_path(project_root=self.project_root),
                        project_root=self.project_root,
                    )
                ),
                "dataset_readme_path": str(
                    self.docker_runner.host_path_to_container_path(
                        build_ai4s_dataset_readme_path(project_root=self.project_root),
                        project_root=self.project_root,
                    )
                ),
                "status_policy": {
                    "ready": AI4S_DATASET_READY_STATUS,
                    "needs_refresh": AI4S_DATASET_NEEDS_REFRESH_STATUS,
                    "incomplete_download": AI4S_DATASET_INCOMPLETE_STATUS,
                    "broken": AI4S_DATASET_BROKEN_STATUS,
                },
                "host_persistence_protocol": {
                    "reuse_ready_entries_before_remote_download": True,
                    "refresh_catalog_and_readme_after_changes": True,
                    "partial_downloads_must_not_be_treated_as_usable": True,
                },
            },
        }

    @staticmethod
    def _resolve_codex_execution_mode(
        *,
        stage_policy: Optional[dict[str, Any]],
        follow_up_context: Optional[dict[str, Any]],
    ) -> str:
        stage_payload = stage_policy if isinstance(stage_policy, dict) else {}
        follow_up_payload = (
            follow_up_context if isinstance(follow_up_context, dict) else {}
        )
        for value in (
            follow_up_payload.get("codex_execution_mode_override", ""),
            stage_payload.get("codex_execution_mode_override", ""),
            ExperimentConfig.CODEX_EXECUTION_MODE,
        ):
            normalized = str(value or "").strip().lower()
            if normalized in {"live", "dry_run"}:
                return normalized
        return "dry_run"

    @staticmethod
    def _resolve_codex_sandbox(
        *,
        stage_policy: Optional[dict[str, Any]],
        follow_up_context: Optional[dict[str, Any]],
    ) -> str:
        stage_payload = stage_policy if isinstance(stage_policy, dict) else {}
        follow_up_payload = (
            follow_up_context if isinstance(follow_up_context, dict) else {}
        )
        for value in (
            follow_up_payload.get("codex_sandbox_override", ""),
            stage_payload.get("codex_sandbox_override", ""),
            ExperimentConfig.CODEX_SANDBOX,
        ):
            normalized = str(value or "").strip().lower()
            if normalized:
                return normalized
        return "workspace-write"

    @staticmethod
    def _resolve_effective_codex_sandbox(
        *,
        requested_sandbox: Any,
        execution_mode: Any,
    ) -> str:
        normalized_requested = (
            str(requested_sandbox or "workspace-write").strip().lower()
            or "workspace-write"
        )
        normalized_execution_mode = str(execution_mode or "").strip().lower()
        if (
            normalized_execution_mode == "live"
            and normalized_requested == "workspace-write"
        ):
            return "danger-full-access"
        return normalized_requested

    @staticmethod
    def _describe_codex_sandbox_resolution(
        *,
        requested_sandbox: Any,
        resolved_sandbox: Any,
        execution_mode: Any,
    ) -> str:
        normalized_requested = (
            str(requested_sandbox or "workspace-write").strip().lower()
            or "workspace-write"
        )
        normalized_resolved = (
            str(resolved_sandbox or "workspace-write").strip().lower()
            or "workspace-write"
        )
        normalized_execution_mode = str(execution_mode or "").strip().lower()
        if (
            normalized_execution_mode == "live"
            and normalized_requested == "workspace-write"
            and normalized_resolved == "danger-full-access"
        ):
            return "live_docker_workspace_write_requires_outer_container_isolation"
        if normalized_requested == normalized_resolved:
            return "requested_sandbox_applied"
        return "requested_sandbox_normalized"

    def _build_resume_policy(
        self,
        *,
        experiment_id: str,
        run_id: str,
        artifact_scope_id: str,
        requested_stage: str,
        hypothesis: str,
        domain: str,
        resume_from: Optional[str],
        sandbox_mode: str,
        follow_up_context: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        normalized_requested_mode = self._normalize_codex_sandbox_mode(sandbox_mode)
        resume_requested = bool(str(resume_from or "").strip())
        run_dir = build_codex_runs_root(project_root=self.project_root) / run_id
        shared_dir = run_dir / "shared"
        existing_run_state_detected = run_dir.exists()
        host_status_payload = self._load_json_file(
            build_codex_run_host_status_path(
                run_id,
                project_root=self.project_root,
            )
        )
        host_current_stage = normalize_stage(host_status_payload.get("current_stage", "")) or str(
            host_status_payload.get("current_stage", "") or ""
        ).strip()
        host_status_value = str(host_status_payload.get("status", "") or "").strip().lower()
        host_executor_session_index = int(
            host_status_payload.get("executor_session_index", 0) or 0
        )
        latest_stage_attempt_index = max(
            0,
            find_next_codex_stage_executor_attempt_index(
                run_id,
                requested_stage,
                project_root=self.project_root,
            )
            - 1,
        )
        latest_legacy_attempt_index_for_host_session = max(
            0,
            (
                find_next_codex_executor_attempt_index(
                    run_id,
                    host_executor_session_index,
                    project_root=self.project_root,
                )
                - 1
            )
            if host_executor_session_index > 0
            else 0,
        )
        existing_reviewer_rounds = max(
            0,
            find_next_codex_stage_reviewer_review_index(
                run_id,
                requested_stage,
                project_root=self.project_root,
            )
            - 1,
        )
        existing_executor_sessions = max(
            0,
            find_next_codex_executor_session_index(
                run_id,
                project_root=self.project_root,
            )
            - 1,
            host_executor_session_index,
        )
        reviewer_round_index = (
            find_next_codex_stage_reviewer_review_index(
                run_id,
                requested_stage,
                project_root=self.project_root,
            )
            if existing_run_state_detected
            else 1
        )
        active_executor_stage_session = self._get_executor_stage_session(
            run_id=run_id,
            current_stage=requested_stage,
        )
        prior_stage_summary = (
            follow_up_context.get("prior_stage_summary", {})
            if isinstance(follow_up_context, dict)
            and isinstance(follow_up_context.get("prior_stage_summary", {}), dict)
            else {}
        )
        prior_stage_name = normalize_stage(prior_stage_summary.get("current_stage", "")) or str(
            prior_stage_summary.get("current_stage", "") or ""
        ).strip()
        executor_session_reused = bool(active_executor_stage_session)
        prior_executor_session_index = int(
            prior_stage_summary.get("executor_session_index", 0) or 0
        )
        prior_executor_attempt_index = int(
            prior_stage_summary.get("executor_attempt_index", 0) or 0
        )
        if active_executor_stage_session:
            executor_session_index = int(
                active_executor_stage_session.get("executor_session_index", 1) or 1
            )
            persisted_active_attempt_index = int(
                active_executor_stage_session.get("executor_attempt_index", 0) or 0
            )
            next_stage_attempt_index = find_next_codex_stage_executor_attempt_index(
                run_id,
                requested_stage,
                project_root=self.project_root,
            )
            next_legacy_attempt_index = find_next_codex_executor_attempt_index(
                run_id,
                executor_session_index,
                project_root=self.project_root,
            )
            executor_attempt_index = int(
                max(
                    1,
                    next_stage_attempt_index,
                    next_legacy_attempt_index,
                    persisted_active_attempt_index + 1 if persisted_active_attempt_index > 0 else 1,
                )
                or 1
            )
        elif prior_executor_session_index > 0:
            if prior_stage_name == requested_stage:
                executor_session_index = prior_executor_session_index
                executor_attempt_index = max(1, prior_executor_attempt_index + 1)
            else:
                executor_session_index = prior_executor_session_index + 1
                executor_attempt_index = 1
        elif (
            existing_run_state_detected
            and max(latest_stage_attempt_index, latest_legacy_attempt_index_for_host_session) > 0
            and host_current_stage == requested_stage
            and host_executor_session_index > 0
            and host_status_value not in {"completed", "skipped"}
        ):
            executor_session_index = host_executor_session_index
            executor_attempt_index = max(
                latest_stage_attempt_index,
                latest_legacy_attempt_index_for_host_session,
            ) + 1
        elif (
            existing_run_state_detected
            and max(latest_stage_attempt_index, latest_legacy_attempt_index_for_host_session) > 0
            and host_current_stage == requested_stage
        ):
            next_legacy_session_index = (
                find_next_codex_executor_session_index(
                    run_id,
                    project_root=self.project_root,
                )
                if existing_run_state_detected
                else 1
            )
            executor_session_index = max(
                1,
                next_legacy_session_index,
                host_executor_session_index + 1 if host_executor_session_index > 0 else 1,
            )
            executor_attempt_index = max(
                latest_stage_attempt_index,
                latest_legacy_attempt_index_for_host_session,
            ) + 1
        else:
            next_legacy_session_index = (
                find_next_codex_executor_session_index(
                    run_id,
                    project_root=self.project_root,
                )
                if existing_run_state_detected
                else 1
            )
            executor_session_index = max(
                1,
                next_legacy_session_index,
                host_executor_session_index + 1 if host_executor_session_index > 0 else 1,
            )
            executor_attempt_index = 1
        if executor_session_reused:
            resume_mode = "active_stage_session_reuse"
            strategy_reason = "reuse_active_stage_scientific_session"
            fresh_container_required = False
        elif resume_requested:
            resume_mode = (
                "fresh_container_resume"
                if existing_run_state_detected
                else "fresh_container_resume_without_prior_run"
            )
            strategy_reason = (
                "explicit_resume_reuses_host_persistent_state_only"
                if existing_run_state_detected
                else "explicit_resume_without_existing_codex_run_falls_back_to_fresh_container"
            )
            fresh_container_required = True
        else:
            resume_mode = "fresh_start"
            strategy_reason = "fresh_codex_execution_unit"
            fresh_container_required = True

        host_state_reuse = {
            "results_scope_root": bool(resume_requested and existing_run_state_detected),
            "codex_run_shared_state": bool(resume_requested and shared_dir.exists()),
            "ai4s_datasets_root": True,
            "workspace_copy": executor_session_reused,
            "codex_home": executor_session_reused,
            "executor_logs": False,
            "executor_output": False,
            "reviewer_logs": False,
            "reviewer_output": False,
            "reviewer_hidden_state": False,
        }
        reused_host_paths = []
        if host_state_reuse["results_scope_root"]:
            reused_host_paths.append(str((self.project_root / "results" / artifact_scope_id).resolve()))
        if host_state_reuse["codex_run_shared_state"]:
            reused_host_paths.append(str(shared_dir.resolve()))
        if host_state_reuse["ai4s_datasets_root"]:
            reused_host_paths.append(str((self.project_root / "ai4s_datasets").resolve()))
        if executor_session_reused:
            for key_name in ("workspace_copy_dir", "codex_home_dir"):
                candidate = str(
                    active_executor_stage_session.get(key_name, "") or ""
                ).strip()
                if candidate:
                    reused_host_paths.append(str(Path(candidate).resolve()))

        recreated_paths = [
            str(
                build_codex_stage_executor_workspace_copy_dir(
                    run_id,
                    requested_stage,
                    project_root=self.project_root,
                ).resolve()
            ),
            str(
                (
                    build_codex_stage_executor_workspace_copy_dir(
                        run_id,
                        requested_stage,
                        project_root=self.project_root,
                    ).parent
                    / "codex_home"
                ).resolve()
            ),
            str(
                (
                    build_codex_stage_executor_attempt_dir(
                        run_id,
                        requested_stage,
                        executor_attempt_index,
                        project_root=self.project_root,
                    )
                    / "logs"
                ).resolve()
            ),
            str(
                (
                    build_codex_stage_executor_attempt_dir(
                        run_id,
                        requested_stage,
                        executor_attempt_index,
                        project_root=self.project_root,
                    )
                    / "output"
                ).resolve()
            ),
            str(
                (
                    build_codex_stage_reviewer_review_dir(
                        run_id,
                        requested_stage,
                        reviewer_round_index,
                        project_root=self.project_root,
                    )
                    / "workspace_copy"
                ).resolve()
            ),
            str(
                (
                    build_codex_stage_reviewer_review_dir(
                        run_id,
                        requested_stage,
                        reviewer_round_index,
                        project_root=self.project_root,
                    )
                    / "codex_home"
                ).resolve()
            ),
            str(
                (
                    build_codex_stage_reviewer_review_dir(
                        run_id,
                        requested_stage,
                        reviewer_round_index,
                        project_root=self.project_root,
                    )
                    / "logs"
                ).resolve()
            ),
            str(
                (
                    build_codex_stage_reviewer_review_dir(
                        run_id,
                        requested_stage,
                        reviewer_round_index,
                        project_root=self.project_root,
                    )
                    / "output"
                ).resolve()
            ),
        ]

        return {
            "schema_version": "codex_resume_policy_v1",
            "experiment_id": experiment_id,
            "run_id": run_id,
            "artifact_scope_id": artifact_scope_id,
            "hypothesis_fingerprint": self._fingerprint_hypothesis(hypothesis),
            "domain": domain,
            "resume_requested": resume_requested,
            "resume_from": str(resume_from or "").strip(),
            "resume_mode": resume_mode,
            "requested_sandbox_mode": normalized_requested_mode,
            "effective_sandbox_mode": "new",
            "strategy_reason": strategy_reason,
            "fresh_container_required": fresh_container_required,
            "existing_run_state_detected": existing_run_state_detected,
            "host_reviewer_status": str(
                host_status_payload.get("reviewer_status", "") or ""
            ).strip(),
            "existing_executor_sessions": existing_executor_sessions,
            "existing_reviewer_rounds": existing_reviewer_rounds,
            "existing_stage_attempts": max(
                latest_stage_attempt_index,
                latest_legacy_attempt_index_for_host_session,
            ),
            "executor_session_scope": "scientific_stage",
            "executor_session_reused": executor_session_reused,
            "executor_session_index": executor_session_index,
            "executor_attempt_index": executor_attempt_index,
            "executor_session_stage": requested_stage,
            "reviewer_round_index": reviewer_round_index,
            "host_state_reuse": host_state_reuse,
            "reused_host_paths": reused_host_paths,
            "recreated_paths": recreated_paths,
        }

    def _executor_stage_session_key(
        self,
        *,
        run_id: str,
        current_stage: str,
    ) -> tuple[str, str]:
        return (
            str(run_id or "").strip(),
            str(current_stage or "").strip(),
        )

    def _get_executor_stage_session(
        self,
        *,
        run_id: str,
        current_stage: str,
    ) -> dict[str, Any]:
        if not hasattr(self, "_executor_stage_sessions"):
            self._executor_stage_sessions = {}
        key = self._executor_stage_session_key(
            run_id=run_id,
            current_stage=current_stage,
        )
        session = self._executor_stage_sessions.get(key, {})
        if isinstance(session, dict) and session:
            return dict(session)
        persisted_session = self._load_persisted_executor_stage_session(
            run_id=run_id,
            current_stage=current_stage,
        )
        if persisted_session:
            self._executor_stage_sessions[key] = dict(persisted_session)
            return dict(persisted_session)
        return {}

    def _remember_executor_stage_session(
        self,
        *,
        run_id: str,
        current_stage: str,
        session_payload: dict[str, Any],
    ) -> None:
        if not hasattr(self, "_executor_stage_sessions"):
            self._executor_stage_sessions = {}
        key = self._executor_stage_session_key(
            run_id=run_id,
            current_stage=current_stage,
        )
        persisted_payload = self._build_persisted_executor_stage_session_payload(
            run_id=run_id,
            current_stage=current_stage,
            session_payload=session_payload,
            existing_payload=self._load_persisted_executor_stage_session(
                run_id=run_id,
                current_stage=current_stage,
            ),
        )
        self._executor_stage_sessions[key] = dict(persisted_payload)
        self._persist_executor_stage_session(
            run_id=run_id,
            payload=persisted_payload,
        )

    def _cleanup_executor_stage_session(
        self,
        *,
        run_id: str,
        current_stage: str,
    ) -> None:
        if not hasattr(self, "_executor_stage_sessions"):
            self._executor_stage_sessions = {}
        key = self._executor_stage_session_key(
            run_id=run_id,
            current_stage=current_stage,
        )
        session = self._executor_stage_sessions.pop(key, {})
        if not isinstance(session, dict) or not session:
            session = self._load_persisted_executor_stage_session(
                run_id=run_id,
                current_stage=current_stage,
            )
        container_name = str(session.get("container_name", "") or "").strip()
        self._clear_persisted_executor_stage_session(
            run_id=run_id,
            current_stage=current_stage,
            executor_session_index=session.get("executor_session_index"),
            container_name=container_name,
        )
        docker_runner = getattr(self, "docker_runner", None)
        cleanup = getattr(docker_runner, "cleanup_session_container", None)
        if not callable(cleanup) or not container_name:
            return
        cleanup(container_name=container_name)

    def _cleanup_all_executor_stage_sessions(self) -> None:
        if not hasattr(self, "_executor_stage_sessions"):
            self._executor_stage_sessions = {}
        active_sessions = [
            (key, dict(value))
            for key, value in self._executor_stage_sessions.items()
            if isinstance(value, dict)
        ]
        self._executor_stage_sessions.clear()
        docker_runner = getattr(self, "docker_runner", None)
        cleanup = getattr(docker_runner, "cleanup_session_container", None)
        if not callable(cleanup):
            return
        for _key, session in active_sessions:
            container_name = str(session.get("container_name", "") or "").strip()
            self._clear_persisted_executor_stage_session(
                run_id=str(session.get("run_id", "") or "").strip(),
                current_stage=str(session.get("current_stage", "") or "").strip(),
                executor_session_index=session.get("executor_session_index"),
                container_name=container_name,
            )
            if not container_name:
                continue
            cleanup(container_name=container_name)

    def _docker_runner_supports_executor_stage_sessions(self) -> bool:
        required_methods = (
            "start_session_container",
            "run_command_in_session",
            "cleanup_session_container",
        )
        return all(callable(getattr(self.docker_runner, name, None)) for name in required_methods)

    @staticmethod
    def _build_executor_stage_session_container_name(
        *,
        run_id: str,
        current_stage: str,
        executor_session_index: int,
    ) -> str:
        normalized_session_index = max(1, int(executor_session_index or 1))
        base = (
            f"codex-session-executor-{run_id}-{current_stage}-{normalized_session_index:02d}"
        ).lower()
        sanitized = [
            ch if ch.isalnum() or ch in {"-", "_", "."} else "-"
            for ch in base
        ]
        collapsed = "".join(sanitized).strip("-._")
        return collapsed[:120] or "codex-session-executor"

    def _build_persisted_executor_stage_session_payload(
        self,
        *,
        run_id: str,
        current_stage: str,
        session_payload: dict[str, Any],
        existing_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        existing = existing_payload if isinstance(existing_payload, dict) else {}
        payload = dict(session_payload) if isinstance(session_payload, dict) else {}
        now = self._build_active_host_run_timestamp()
        payload["schema_version"] = "codex_active_executor_session_v1"
        payload["session_status"] = str(
            payload.get("status", payload.get("session_status", "active")) or "active"
        ).strip() or "active"
        payload["status"] = payload["session_status"]
        payload["run_id"] = str(run_id or "").strip()
        payload["current_stage"] = self._normalize_requested_stage(current_stage)
        payload["stage_name"] = payload["current_stage"]
        payload["executor_session_index"] = int(
            payload.get(
                "executor_session_index",
                existing.get("executor_session_index", 0),
            )
            or 0
        )
        payload["executor_attempt_index"] = int(
            payload.get(
                "executor_attempt_index",
                existing.get("executor_attempt_index", 0),
            )
            or 0
        )
        payload["container_name"] = str(payload.get("container_name", "") or "").strip()
        payload["current_stage_generated_dir"] = str(
            payload.get(
                "current_stage_generated_dir",
                existing.get("current_stage_generated_dir", ""),
            )
            or ""
        ).strip()
        carried_generated_dirs = payload.get(
            "carried_generated_dirs",
            existing.get("carried_generated_dirs", []),
        )
        payload["carried_generated_dirs"] = [
            str(item).strip()
            for item in (carried_generated_dirs if isinstance(carried_generated_dirs, list) else [])
            if str(item).strip()
        ]
        payload["started_at"] = str(existing.get("started_at", "") or "").strip() or now
        payload["heartbeat_at"] = now
        return payload

    def _persist_executor_stage_session(
        self,
        *,
        run_id: str,
        payload: dict[str, Any],
    ) -> None:
        project_root = getattr(self, "project_root", None)
        normalized_run_id = str(run_id or "").strip()
        if not normalized_run_id or not isinstance(project_root, Path):
            return
        target_path = build_codex_shared_active_executor_session_path(
            normalized_run_id,
            project_root=project_root,
        )
        target_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(target_path, payload, ensure_ascii=False, indent=2)

    def _load_persisted_executor_stage_session(
        self,
        *,
        run_id: str,
        current_stage: str,
    ) -> dict[str, Any]:
        project_root = getattr(self, "project_root", None)
        normalized_run_id = str(run_id or "").strip()
        if not normalized_run_id or not isinstance(project_root, Path):
            return {}
        target_path = build_codex_shared_active_executor_session_path(
            normalized_run_id,
            project_root=project_root,
        )
        payload = self._load_json_file(target_path)
        if not payload:
            return {}
        if str(payload.get("run_id", "") or "").strip() != normalized_run_id:
            return {}
        persisted_stage = self._normalize_requested_stage(
            payload.get("current_stage", "")
        )
        if persisted_stage != self._normalize_requested_stage(current_stage):
            return {}
        return dict(payload)

    def _clear_persisted_executor_stage_session(
        self,
        *,
        run_id: str,
        current_stage: str,
        executor_session_index: Any | None = None,
        container_name: str | None = None,
    ) -> None:
        project_root = getattr(self, "project_root", None)
        normalized_run_id = str(run_id or "").strip()
        if not normalized_run_id or not isinstance(project_root, Path):
            return
        target_path = build_codex_shared_active_executor_session_path(
            normalized_run_id,
            project_root=project_root,
        )
        payload = self._load_json_file(target_path)
        if not payload:
            return
        persisted_stage = self._normalize_requested_stage(
            payload.get("current_stage", "")
        )
        if current_stage and persisted_stage != self._normalize_requested_stage(current_stage):
            return
        normalized_container_name = str(container_name or "").strip()
        persisted_container_name = str(payload.get("container_name", "") or "").strip()
        if (
            normalized_container_name
            and persisted_container_name
            and persisted_container_name != normalized_container_name
        ):
            return
        if executor_session_index is not None:
            try:
                normalized_session_index = int(executor_session_index)
            except (TypeError, ValueError):
                normalized_session_index = 0
            persisted_session_index = int(
                payload.get("executor_session_index", 0)
                or 0
            )
            if normalized_session_index > 0 and persisted_session_index not in (
                0,
                normalized_session_index,
            ):
                return
        try:
            target_path.unlink(missing_ok=True)
        except OSError:
            return

    @staticmethod
    def _normalize_codex_sandbox_mode(value: str) -> str:
        mode = str(value or "new").strip().lower()
        if mode not in {"auto", "reuse", "new"}:
            return "new"
        return mode

    @staticmethod
    def _build_container_exec_args(cli_command: list[str]) -> list[str]:
        if not isinstance(cli_command, list):
            return []
        try:
            exec_index = cli_command.index("exec")
        except ValueError:
            return list(cli_command)
        return list(cli_command[exec_index:])

    @staticmethod
    def _build_host_visible_cli_plan_command(
        cli_command: list[str],
        binary_parts: Any,
    ) -> list[str]:
        if not isinstance(cli_command, list):
            return []
        try:
            exec_index = cli_command.index("exec")
        except ValueError:
            return list(cli_command)
        configured_binary = [
            str(item).strip()
            for item in (binary_parts if isinstance(binary_parts, (list, tuple)) else [])
            if str(item).strip()
        ]
        if not configured_binary:
            configured_binary = [
                str(item).strip()
                for item in cli_command[:exec_index]
                if str(item).strip()
            ]
        return [*configured_binary, *cli_command[exec_index:]]

    def _build_codex_container_env(
        self,
        resolved_model_config: dict[str, Any],
        *,
        container_codex_home_path: str = "",
    ) -> dict[str, str]:
        payload = resolved_model_config if isinstance(resolved_model_config, dict) else {}
        env: dict[str, str] = {}
        api_key = str(payload.get("api_key", "") or "").strip()
        base_url = str(payload.get("base_url", "") or "").strip()
        if api_key:
            env["OPENAI_API_KEY"] = api_key
        if base_url:
            env["OPENAI_BASE_URL"] = base_url
        if str(container_codex_home_path or "").strip():
            env["CODEX_HOME"] = str(container_codex_home_path).strip()
        return env

    @classmethod
    def _resolve_observable_container_mode(
        cls,
        *,
        stage_policy: Optional[dict[str, Any]],
        follow_up_context: Optional[dict[str, Any]],
    ) -> bool:
        stage_payload = stage_policy if isinstance(stage_policy, dict) else {}
        follow_up_payload = (
            follow_up_context if isinstance(follow_up_context, dict) else {}
        )
        for value in (
            follow_up_payload.get("codex_docker_observable_mode_override", None),
            stage_payload.get("codex_docker_observable_mode_override", None),
        ):
            normalized = cls._coerce_optional_bool(value)
            if normalized is not None:
                return normalized
        return bool(ExperimentConfig.CODEX_DOCKER_OBSERVABLE_MODE)

    @staticmethod
    def _coerce_optional_bool(value: Any) -> bool | None:
        if isinstance(value, bool):
            return value
        text = str(value or "").strip().lower()
        if not text:
            return None
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off"}:
            return False
        return None

    @staticmethod
    def _normalize_gpu_mode(value: Any) -> str:
        normalized = str(value or "").strip().lower()
        if normalized in {"off", "prefer", "require"}:
            return normalized
        return "off"

    @staticmethod
    def _build_observable_container_name(
        *,
        role: str,
        run_id: str,
        ordinal: int,
    ) -> str:
        prefix = str(
            ExperimentConfig.CODEX_DOCKER_CONTAINER_NAME_PREFIX
            or "codex-observe"
        ).strip()
        base = f"{prefix}-{role}-{run_id}-{ordinal:02d}".lower()
        sanitized = [
            ch if ch.isalnum() or ch in {"-", "_", "."} else "-"
            for ch in base
        ]
        collapsed = "".join(sanitized).strip("-._")
        if not collapsed:
            return "codex-observe"
        return collapsed[:120]

    def _docker_runner_accepts_kwarg(self, param_name: str) -> bool:
        run_container = getattr(self.docker_runner, "run_container", None)
        if not callable(run_container):
            return False
        try:
            signature = inspect.signature(run_container)
        except (TypeError, ValueError):
            return True
        for parameter in signature.parameters.values():
            if parameter.kind == inspect.Parameter.VAR_KEYWORD:
                return True
        return param_name in signature.parameters

    @staticmethod
    def _build_run_local_codex_config_toml(
        resolved_model_config: dict[str, Any],
    ) -> str:
        payload = resolved_model_config if isinstance(resolved_model_config, dict) else {}
        model_name = str(payload.get("model", "") or "").strip() or "gpt-5.4"
        base_url = str(payload.get("base_url", "") or "").strip() or "https://api.openai.com/v1"
        reasoning_effort = str(payload.get("reasoning_effort", "") or "").strip()
        lines = [
            'model_provider = "project_provider"',
            f'model = "{model_name}"',
            'disable_response_storage = true',
            "",
            "[model_providers.project_provider]",
            'name = "project_provider"',
            f'base_url = "{base_url}"',
            'wire_api = "responses"',
            "requires_openai_auth = true",
        ]
        if reasoning_effort:
            lines.insert(2, f'model_reasoning_effort = "{reasoning_effort}"')
        return "\n".join(lines) + "\n"

    @staticmethod
    def _build_run_local_codex_auth_payload(
        resolved_model_config: dict[str, Any],
    ) -> dict[str, str]:
        payload = resolved_model_config if isinstance(resolved_model_config, dict) else {}
        api_key = str(payload.get("api_key", "") or "").strip()
        if not api_key:
            return {}
        return {
            "OPENAI_API_KEY": api_key,
        }

    def _build_codex_container_extra_args(
        self,
        *,
        container_entrypoint: str,
        gpu_mode: str = "off",
    ) -> list[str]:
        extra_args = ["--entrypoint", str(container_entrypoint or "/usr/local/bin/codex")]
        if self._normalize_gpu_mode(gpu_mode) in {"prefer", "require"}:
            extra_args.extend(["--gpus", "all"])
        if bool(ExperimentConfig.CODEX_MOUNT_HOST_CLI):
            codex_host_path = self._resolve_container_codex_binary_host_path()
            rg_host_path = self._resolve_container_rg_binary_host_path()
            if codex_host_path:
                extra_args.extend(
                    ["-v", f"{str(codex_host_path)}:{container_entrypoint}:ro"]
                )
            if rg_host_path:
                extra_args.extend(["-v", f"{str(rg_host_path)}:/usr/local/bin/rg:ro"])
        return extra_args

    def _build_executor_session_container_extra_args(
        self,
        *,
        gpu_mode: str = "off",
    ) -> list[str]:
        extra_args: list[str] = []
        if self._normalize_gpu_mode(gpu_mode) in {"prefer", "require"}:
            extra_args.extend(["--gpus", "all"])
        if bool(ExperimentConfig.CODEX_MOUNT_HOST_CLI):
            codex_host_path = self._resolve_container_codex_binary_host_path()
            rg_host_path = self._resolve_container_rg_binary_host_path()
            if codex_host_path:
                extra_args.extend(
                    ["-v", f"{str(codex_host_path)}:/usr/local/bin/codex:ro"]
                )
            if rg_host_path:
                extra_args.extend(["-v", f"{str(rg_host_path)}:/usr/local/bin/rg:ro"])
        return extra_args

    def _resolve_container_codex_binary_host_path(self) -> str:
        configured_binary = str(ExperimentConfig.CODEX_CLI_BINARY or "codex").strip()
        resolved = shutil.which(configured_binary)
        if not resolved:
            return ""
        candidate = Path(resolved).resolve()
        linux_sibling = self._resolve_linux_extension_binary(candidate, "codex")
        if linux_sibling:
            return str(linux_sibling)
        if candidate.exists() and candidate.suffix.lower() != ".exe":
            return str(candidate)
        return ""

    def _resolve_container_rg_binary_host_path(self) -> str:
        configured_binary = str(ExperimentConfig.CODEX_CLI_BINARY or "codex").strip()
        resolved = shutil.which(configured_binary)
        if resolved:
            candidate = Path(resolved).resolve()
            linux_sibling = self._resolve_linux_extension_binary(candidate, "rg")
            if linux_sibling:
                return str(linux_sibling)
        rg_resolved = shutil.which("rg")
        if not rg_resolved:
            return ""
        candidate = Path(rg_resolved).resolve()
        if candidate.exists() and candidate.suffix.lower() != ".exe":
            return str(candidate)
        return ""

    @staticmethod
    def _resolve_linux_extension_binary(candidate: Path, binary_name: str) -> Path | None:
        try:
            if candidate.parent.name == "windows-x86_64":
                sibling = candidate.parent.parent / "linux-x86_64" / binary_name
                if sibling.exists():
                    return sibling.resolve()
        except Exception:
            return None
        return None

    @staticmethod
    def _build_executor_prompt(
        *,
        current_stage_context: dict[str, Any],
        required_artifact_keys: tuple[str, ...],
        container_codex_home_path: str = "",
        current_stage_context_path: str = "",
        stage_handoff_path: str = "",
    ) -> str:
        required_keys_text = ", ".join(required_artifact_keys)
        skill_reference_root = (
            str(container_codex_home_path or "").strip() + "/skills/ai4s-current-run/references"
            if str(container_codex_home_path or "").strip()
            else "$CODEX_HOME/skills/ai4s-current-run/references"
        )
        prompt_lines = [
            "You are the Codex executor for experiment validation.",
            "Use the run-local skills already mounted in $CODEX_HOME/skills:",
            "- ai4s-experiment-executor",
            "- ai4s-artifact-contract",
            "- ai4s-current-run",
            f"Active stage: {current_stage_context.get('current_stage', '')}",
            f"Artifact scope id: {current_stage_context.get('artifact_scope_id', '')}",
            "Start by reading these run-local references:",
            f"- {skill_reference_root}/executor_brief.json",
            f"- {skill_reference_root}/stage_context.json",
            f"- {skill_reference_root}/stage_handoff.json",
            f"- {skill_reference_root}/validation_design_review.json",
            f"- {skill_reference_root}/runtime_fingerprint_contract.json",
            f"- {skill_reference_root}/follow_up_experiment_plan.json",
            f"- {skill_reference_root}/hypothesis.md",
            f"- {skill_reference_root}/objective.md",
            "If dataset behavior matters, also read:",
            f"- {skill_reference_root}/stage1_dataset_slice_plan.json",
            f"- {skill_reference_root}/dataset_policy.json",
            f"- {skill_reference_root}/dataset_access_policy.json",
            f"- {skill_reference_root}/dataset_registry_snapshot.json",
            "General external retrieval is disabled; remote access is allowed only for restricted dataset acquisition under dataset_access_policy.json.",
            "Stay inside experiment validation only.",
            "Write required artifacts on disk for the active stage only.",
            "Do not inline artifact contents into the final JSON response.",
            "Do not declare implementation_review or stage_transition complete.",
            "Always include hypothesis_update_proposal in the final JSON output.",
            "Use hypothesis_update_proposal.status='no_change' when no refinement is proposed.",
            "Use hypothesis_update_proposal.status='proposed' only when this attempt genuinely proposes a refined hypothesis.",
            f"Required canonical artifact keys: {required_keys_text}",
            "Return a final JSON object that matches the provided output schema.",
        ]
        if str(current_stage_context.get("current_stage", "") or "").strip() == "stage1_basic_validation":
            stage1_dataset_slice_plan = (
                current_stage_context.get("stage1_dataset_slice_plan", {})
                if isinstance(current_stage_context.get("stage1_dataset_slice_plan", {}), dict)
                else {}
            )
            stage1_execution_budget = (
                stage1_dataset_slice_plan.get("execution_budget", {})
                if isinstance(stage1_dataset_slice_plan.get("execution_budget", {}), dict)
                else {}
            )
            exact_slice_selection = (
                stage1_dataset_slice_plan.get("exact_slice_selection", {})
                if isinstance(stage1_dataset_slice_plan.get("exact_slice_selection", {}), dict)
                else {}
            )
            selected_paths = [
                str(item).strip()
                for item in exact_slice_selection.get("selected_paths", [])
                if str(item).strip()
            ]
            dataset_access_policy = (
                current_stage_context.get("dataset_access_policy", {})
                if isinstance(current_stage_context.get("dataset_access_policy", {}), dict)
                else {}
            )
            restricted_model_network_allowed = bool(
                dataset_access_policy.get("restricted_model_network_allowed", False)
            )
            allowed_model_source_families = [
                str(item).strip()
                for item in dataset_access_policy.get("allowed_model_source_families", [])
                if str(item).strip()
            ]
            public_pretrained_backbone_cache_root = str(
                dataset_access_policy.get("public_pretrained_backbone_cache_root", "")
                or ""
            ).strip()
            allowed_public_pretrained_backbone_model_ids = [
                str(item).strip()
                for item in dataset_access_policy.get(
                    "allowed_public_pretrained_backbone_model_ids",
                    [],
                )
                if str(item).strip()
            ]
            max_training_epochs = int(
                stage1_execution_budget.get("max_training_epochs", 0) or 0
            )
            max_model_variants = int(
                stage1_execution_budget.get("max_model_variants", 0) or 0
            )
            stage_runtime_config = (
                current_stage_context.get("stage_runtime_config", {})
                if isinstance(current_stage_context.get("stage_runtime_config", {}), dict)
                else {}
            )
            artifact_schema = (
                stage_runtime_config.get("artifact_schema", {})
                if isinstance(stage_runtime_config.get("artifact_schema", {}), dict)
                else {}
            )
            validator_script_path = str(
                artifact_schema.get("validator_script_path", "") or ""
            ).strip()
            prompt_lines.extend(
                [
                    "Stage 1 hard execution limits:",
                    "- Read executor_brief.json first and obey its critical_constraints block as host-enforced limits.",
                    (
                        f"- HARD DATA SCOPE: use exactly these Stage 1 files: {', '.join(selected_paths)}."
                        if selected_paths
                        else "- HARD DATA SCOPE: use the exact Stage 1 dataset slice from stage1_dataset_slice_plan.json."
                    ),
                    (
                        f"- HARD EPOCH CAP: never exceed {max_training_epochs} training epochs in any single model path."
                        if max_training_epochs > 0
                        else "- HARD EPOCH CAP: keep any training loop short and host-bounded."
                    ),
                    (
                        f"- Reuse the preseeded validator script at {validator_script_path} when present; update it in place instead of inventing a second validator helper."
                        if validator_script_path
                        else "- Reuse the preseeded Stage 1 validator script when present; update it in place instead of inventing a second validator helper."
                    ),
                    "- In dataset_manifest.json, keep at least one provenance field directly on data_source: dataset_id, url, version, or citation.",
                    "- For the local ai4s_datasets Stage 1 slice, prefer including both data_source.dataset_id and data_source.citation.",
                    "- Keep Stage 1 to one runnable script plus validator helper files only.",
                    "- Do not use cross-validation, broad sweeps, or multi-model ablations in Stage 1.",
                    (
                        f"- HARD VARIANT CAP: never exceed {max_model_variants} model variants in Stage 1."
                        if max_model_variants > 0
                        else "- HARD VARIANT CAP: keep Stage 1 to one lightweight baseline path and one lightweight hypothesis path."
                    ),
                    "- Do not run a full prototype experiment outside the final stage-owned entrypoint.",
                    "- Write the final stage-owned entrypoint first, then execute that same entrypoint in place.",
                    "- At most one full Stage 1 execution plus one repair rerun before final structured output packaging.",
                    (
                        "- If the hypothesis-faithful pretrained backbone is missing locally, use only the approved restricted model bootstrap path from executor_brief.json / dataset_access_policy.json (official sources: "
                        + ", ".join(allowed_model_source_families)
                        + ") before retrying the final Stage 1 run."
                        if restricted_model_network_allowed and allowed_model_source_families
                        else "- If the hypothesis-faithful pretrained backbone is missing locally, use only the approved restricted model bootstrap path from executor_brief.json / dataset_access_policy.json before retrying the final Stage 1 run."
                        if restricted_model_network_allowed
                        else "- If a required pretrained backbone is unavailable locally, document the concrete blocker truthfully instead of fabricating a proxy execution path."
                    ),
                    (
                        f"- Shared public backbone cache root: {public_pretrained_backbone_cache_root}. Use this root only for approved public pretrained backbones, not for run-scoped checkpoints or stage-generated artifacts."
                        if public_pretrained_backbone_cache_root
                        else "- Keep approved public pretrained backbones in the shared cache root described by executor_brief.json / dataset_access_policy.json, never beside stage-local run artifacts."
                    ),
                    (
                        "- During Stage 1 bootstrap, only these public backbone ids are approved for the shared cache: "
                        + ", ".join(allowed_public_pretrained_backbone_model_ids)
                        + "."
                        if allowed_public_pretrained_backbone_model_ids
                        else "- During Stage 1 bootstrap, only host-approved public backbone ids may enter the shared cache."
                    ),
                    "- Do not stop at checkpoint-readiness probing alone when an approved backbone bootstrap path is available.",
                    "- Do not substitute a proxy, random-init, or artifact-only path for the required Stage 1 scientific execution.",
                    "- Once the final stage-owned entrypoint and validator pass, return the final structured JSON immediately.",
                    "- Do not widen or reselect a broader local subset.",
                    "- Do not turn Stage 1 into a long training job.",
                ]
            )
        if current_stage_context_path:
            prompt_lines.append(
                f"Host-owned stage context JSON: {current_stage_context_path}"
            )
        if stage_handoff_path:
            prompt_lines.append(f"Host-owned stage handoff JSON: {stage_handoff_path}")
        return "\n".join(prompt_lines)

    @staticmethod
    def _build_reviewer_prompt(
        reviewer_input_package: dict[str, Any],
        *,
        container_codex_home_path: str = "",
        reviewer_input_package_path: str = "",
        current_stage_context_path: str = "",
    ) -> str:
        skill_reference_root = (
            str(container_codex_home_path or "").strip() + "/skills/ai4s-current-review/references"
            if str(container_codex_home_path or "").strip()
            else "$CODEX_HOME/skills/ai4s-current-review/references"
        )
        return "\n".join(
            [
                "You are the independent Codex implementation reviewer for experiment validation.",
                "Use the run-local skills already mounted in $CODEX_HOME/skills:",
                "- ai4s-implementation-reviewer",
                "- ai4s-artifact-contract",
                "- ai4s-current-review",
                f"Active stage: {reviewer_input_package.get('current_stage', '')}",
                f"Hypothesis: {reviewer_input_package.get('hypothesis', '')}",
                f"Stage goal: {reviewer_input_package.get('stage_goal', '')}",
                "Start by reading these run-local references:",
                f"- {skill_reference_root}/reviewer_input_package.json",
                f"- {skill_reference_root}/stage_context.json",
                f"- {skill_reference_root}/validation_design_review.json",
                f"- {skill_reference_root}/runtime_fingerprint.json",
                f"- {skill_reference_root}/artifact_validation_summary.json",
                f"- {skill_reference_root}/executor_summary.json",
                f"- {skill_reference_root}/selected_log_excerpts.md",
                "Review only; do not repair code or artifacts.",
                "Do not approve stage_transition.",
                "Use only host-provided evidence and stage-owned artifacts.",
                "Return only `pass` or `revise` as the verdict.",
                "If the verdict is `revise`, include at least one concrete reason and at least one concrete required change.",
                "Include review_attempt and review_limit_reached in the final JSON output.",
                "Return a final JSON object that matches the provided reviewer schema.",
                f"Host-owned reviewer input package JSON: {reviewer_input_package_path}",
                f"Host-owned stage context JSON: {current_stage_context_path}",
            ]
        )

    def _extract_executor_reported_artifact_paths(
        self,
        *,
        executor_output_payload: dict[str, Any],
    ) -> dict[str, str]:
        output_artifacts = (
            executor_output_payload.get("artifacts", {})
            if isinstance(executor_output_payload.get("artifacts", {}), dict)
            else {}
        )
        return {
            str(key): str(value).strip()
            for key, value in output_artifacts.items()
            if str(key).strip() and str(value).strip()
        }

    def _build_artifact_layout(
        self,
        *,
        current_stage: str,
        artifact_scope_id: str,
        stage_runtime_config: dict[str, Any],
        executor_reported_artifact_paths: dict[str, str],
    ) -> dict[str, Any]:
        artifact_schema = (
            stage_runtime_config.get("artifact_schema", {})
            if isinstance(stage_runtime_config.get("artifact_schema", {}), dict)
            else {}
        )
        canonical_container_paths = (
            artifact_schema.get("canonical_artifact_paths", {})
            if isinstance(artifact_schema.get("canonical_artifact_paths", {}), dict)
            else {}
        )
        stage_local_container_paths = (
            artifact_schema.get("stage_local_artifact_paths", {})
            if isinstance(artifact_schema.get("stage_local_artifact_paths", {}), dict)
            else {}
        )
        validator_script_container_path = str(
            artifact_schema.get("validator_script_path", "") or ""
        ).strip()
        validation_report_container_path = str(
            artifact_schema.get("validation_report_path", "") or ""
        ).strip()
        stage_generated_dir_container_path = str(
            artifact_schema.get("stage_generated_dir", "") or ""
        ).strip()
        stage_artifact_dir_container_path = str(
            artifact_schema.get("stage_artifact_dir", "") or ""
        ).strip()

        return {
            "stage_name": current_stage,
            "artifact_scope_id": artifact_scope_id,
            "canonical_container_paths": dict(canonical_container_paths),
            "canonical_host_paths": self._resolve_host_artifact_paths(
                canonical_container_paths
            ),
            "stage_local_container_paths": dict(stage_local_container_paths),
            "stage_local_host_paths": self._resolve_host_artifact_paths(
                stage_local_container_paths
            ),
            "stage_artifact_dir_container_path": stage_artifact_dir_container_path,
            "stage_artifact_dir_host_path": str(
                self._resolve_single_host_path(stage_artifact_dir_container_path)
            ),
            "stage_generated_dir_container_path": stage_generated_dir_container_path,
            "stage_generated_dir_host_path": str(
                self._resolve_single_host_path(stage_generated_dir_container_path)
            ),
            "validator_script_container_path": validator_script_container_path,
            "validator_script_host_path": str(
                self._resolve_single_host_path(validator_script_container_path)
            ),
            "validation_report_container_path": validation_report_container_path,
            "validation_report_host_path": str(
                self._resolve_single_host_path(validation_report_container_path)
            ),
            "executor_reported_artifact_paths": dict(executor_reported_artifact_paths),
        }

    def _resolve_host_artifact_paths(
        self,
        container_artifact_paths: dict[str, Any],
    ) -> dict[str, str]:
        resolver = getattr(self.docker_runner, "container_path_to_host_path", None)
        if not callable(resolver):
            resolver = CodexDockerRunner.container_path_to_host_path
        return {
            str(key): str(
                resolver(
                    value,
                    project_root=self.project_root,
                )
            )
            for key, value in container_artifact_paths.items()
            if str(key).strip() and str(value).strip()
        }

    def _resolve_single_host_path(self, container_path: Any) -> Path:
        resolver = getattr(self.docker_runner, "container_path_to_host_path", None)
        if not callable(resolver):
            resolver = CodexDockerRunner.container_path_to_host_path
        return resolver(
            container_path,
            project_root=self.project_root,
        )

    @staticmethod
    def _annotate_artifact_validation_summary(
        artifact_validation: dict[str, Any],
        *,
        requested_stage: str,
        artifact_scope_id: str,
        artifact_layout: dict[str, Any],
    ) -> dict[str, Any]:
        summary = artifact_validation if isinstance(artifact_validation, dict) else {}
        summary["stage_name"] = requested_stage
        summary["artifact_scope_id"] = artifact_scope_id
        summary["canonical_artifact_paths"] = dict(
            artifact_layout.get("canonical_container_paths", {})
            if isinstance(artifact_layout.get("canonical_container_paths", {}), dict)
            else {}
        )
        summary["host_canonical_artifact_paths"] = dict(
            artifact_layout.get("canonical_host_paths", {})
            if isinstance(artifact_layout.get("canonical_host_paths", {}), dict)
            else {}
        )
        summary["stage_local_artifact_paths"] = dict(
            artifact_layout.get("stage_local_container_paths", {})
            if isinstance(artifact_layout.get("stage_local_container_paths", {}), dict)
            else {}
        )
        summary["host_stage_local_artifact_paths"] = dict(
            artifact_layout.get("stage_local_host_paths", {})
            if isinstance(artifact_layout.get("stage_local_host_paths", {}), dict)
            else {}
        )
        summary["validator_script_path"] = str(
            artifact_layout.get("validator_script_container_path", "") or ""
        )
        summary["validator_script_host_path"] = str(
            artifact_layout.get("validator_script_host_path", "") or ""
        )
        summary["validation_report_path"] = str(
            artifact_layout.get("validation_report_container_path", "") or ""
        )
        summary["validation_report_host_path"] = str(
            artifact_layout.get("validation_report_host_path", "") or ""
        )
        summary["executor_reported_artifact_paths"] = dict(
            artifact_layout.get("executor_reported_artifact_paths", {})
            if isinstance(artifact_layout.get("executor_reported_artifact_paths", {}), dict)
            else {}
        )
        summary["canonical_root_contract_enforced"] = True
        return summary

    @staticmethod
    def _load_json_file(path: Any) -> dict[str, Any]:
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception:
            return {}
        return payload if isinstance(payload, dict) else {}

    @staticmethod
    def _default_hypothesis_update_proposal_payload() -> dict[str, str]:
        return {
            "status": "no_change",
            "proposed_text": "No hypothesis update proposed.",
            "change_summary": "No change proposed in this attempt.",
            "rationale": "Current evidence does not justify a refined hypothesis proposal.",
        }

    @staticmethod
    def _safe_read_text(path: Any) -> str:
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace")
        except Exception:
            return ""

    def read_conversation_file(self, run_id: str, path: str) -> str:
        del run_id
        try:
            host_path = self._resolve_single_host_path(path)
        except Exception:
            host_path = Path(str(path or ""))
        return self._safe_read_text(host_path)

    @staticmethod
    def _remove_file_if_exists(path: Any) -> None:
        try:
            Path(path).unlink(missing_ok=True)
        except Exception:
            return

    @classmethod
    def _truncate_repair_log_excerpt(cls, text: str) -> str:
        rendered = str(text or "").strip()
        if len(rendered) <= cls._EXECUTOR_SELF_REPAIR_LOG_CHAR_LIMIT:
            return rendered
        half = cls._EXECUTOR_SELF_REPAIR_LOG_CHAR_LIMIT // 2
        return (
            rendered[:half].rstrip()
            + "\n...\n[truncated]\n...\n"
            + rendered[-half:].lstrip()
        )

    @classmethod
    def _build_executor_runtime_repair_prompt(
        cls,
        *,
        original_prompt_text: str,
        current_stage: str,
        repair_index: int,
        stdout_text: str,
        stderr_text: str,
    ) -> str:
        prompt_parts = [
            str(original_prompt_text or "").rstrip(),
            "",
            "You are continuing the same executor session after a failed runtime attempt.",
            "Do not discard the current workspace state; inspect the existing generated code, logs, and artifacts, then repair and rerun.",
            f"Repair round: {max(1, int(repair_index or 1))}",
            f"Current stage: {str(current_stage or '').strip()}",
            "Only return the final structured JSON after the active stage is genuinely repaired or you have exhausted a truthful bounded repair attempt.",
            "If the failure is caused by a missing Python dependency inside the active sandbox, you may install it with `python -m pip install ...`, record that command in run_manifest.json package_changes, and rerun.",
            "If you install packages, prefer the smallest direct fix and avoid creating a new environment unless an actual dependency conflict forces it.",
            "",
            "Latest stdout excerpt:",
            "```text",
            cls._truncate_repair_log_excerpt(stdout_text) or "<empty>",
            "```",
            "",
            "Latest stderr excerpt:",
            "```text",
            cls._truncate_repair_log_excerpt(stderr_text) or "<empty>",
            "```",
        ]
        return "\n".join(prompt_parts).strip() + "\n"

    def _maybe_retry_failed_executor_in_session(
        self,
        *,
        run_id: str,
        artifact_scope_id: str,
        current_stage: str,
        executor_session_container_name: str,
        session_support_enabled: bool,
        docker_result: dict[str, Any],
        host_prompt_path: Path,
        host_final_output_path: Path,
        host_parsed_output_path: Path,
        host_stdout_path: Path,
        host_stderr_path: Path,
        logs_dir: Path,
        container_entrypoint: str,
        container_inner_command: list[str],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        summary = {
            "attempted": False,
            "completed": False,
            "events": [],
        }
        if (
            not session_support_enabled
            or not str(executor_session_container_name or "").strip()
            or not callable(getattr(self.docker_runner, "run_command_in_session", None))
            or host_final_output_path.exists()
        ):
            return dict(docker_result), summary

        original_prompt_text = self._safe_read_text(host_prompt_path)
        current_result = dict(docker_result) if isinstance(docker_result, dict) else {}
        for repair_index in range(1, self._EXECUTOR_SELF_REPAIR_MAX_ATTEMPTS + 1):
            if host_final_output_path.exists():
                break
            execution_status = str(
                current_result.get("execution_status", "") or ""
            ).strip()
            if execution_status not in {"failed", "timeout"}:
                break
            if execution_status == "timeout" and not bool(
                current_result.get("session_container_preserved_on_timeout", False)
            ):
                break
            stdout_text = self._safe_read_text(host_stdout_path)
            stderr_text = self._safe_read_text(host_stderr_path)
            if not stdout_text and not stderr_text:
                break

            summary["attempted"] = True
            repair_prompt_text = self._build_executor_runtime_repair_prompt(
                original_prompt_text=original_prompt_text,
                current_stage=current_stage,
                repair_index=repair_index,
                stdout_text=stdout_text,
                stderr_text=stderr_text,
            )
            repair_prompt_path = logs_dir / (
                f"executor_runtime_repair_{repair_index:02d}_prompt.txt"
            )
            self._persist_run_text(
                repair_prompt_path,
                repair_prompt_text,
                run_id=run_id,
                artifact_scope_id=artifact_scope_id,
            )
            self._remove_file_if_exists(host_final_output_path)
            self._remove_file_if_exists(host_parsed_output_path)
            rerun_result = self.docker_runner.run_command_in_session(
                container_name=executor_session_container_name,
                inner_command=[container_entrypoint, *container_inner_command],
                timeout_seconds=ExperimentConfig.CODEX_DOCKER_TIMEOUT_SECONDS,
                stdin_text=repair_prompt_text,
                stdout_path=host_stdout_path,
                stderr_path=host_stderr_path,
                preserve_container_on_timeout=True,
            )
            current_result = dict(rerun_result) if isinstance(rerun_result, dict) else {}
            current_result["image"] = str(
                ExperimentConfig.CODEX_DOCKER_IMAGE or ""
            ).strip()
            summary["events"].append(
                {
                    "repair_index": repair_index,
                    "repair_prompt_txt": str(repair_prompt_path),
                    "rerun_execution_status": str(
                        current_result.get("execution_status", "") or ""
                    ).strip(),
                    "rerun_exit_code": current_result.get("exit_code", None),
                    "rerun_stdout_txt": str(host_stdout_path),
                    "rerun_stderr_txt": str(host_stderr_path),
                }
            )
            if (
                str(current_result.get("execution_status", "") or "").strip() == "timeout"
                and not bool(
                    current_result.get("session_container_preserved_on_timeout", False)
                )
            ):
                self._cleanup_executor_stage_session(
                    run_id=run_id,
                    current_stage=current_stage,
                )
                break

        summary["completed"] = bool(summary["attempted"] and host_final_output_path.exists())
        return current_result, summary

    @staticmethod
    def _normalize_missing_dependency_name(value: Any) -> str:
        return str(value or "").strip().strip("'\"")

    @classmethod
    def _extract_missing_dependency_name_from_logs(
        cls,
        *,
        stdout_path: Any,
        stderr_path: Any,
        attempted_modules: set[str] | None = None,
    ) -> str:
        attempted = {
            cls._normalize_missing_dependency_name(item).lower()
            for item in (attempted_modules or set())
            if cls._normalize_missing_dependency_name(item)
        }
        candidates: list[str] = []
        for text in (
            cls._safe_read_text(stdout_path),
            cls._safe_read_text(stderr_path),
        ):
            if not text:
                continue
            for pattern in cls._MISSING_DEPENDENCY_PATTERNS:
                for match in pattern.finditer(text):
                    normalized = cls._normalize_missing_dependency_name(match.group(1))
                    if normalized:
                        candidates.append(normalized)
        for candidate in reversed(candidates):
            if candidate.lower() not in attempted:
                return candidate
        return ""

    @classmethod
    def _resolve_dependency_install_specs(
        cls,
        module_name: Any,
    ) -> list[str]:
        normalized = cls._normalize_missing_dependency_name(module_name)
        if not normalized:
            return []
        normalized_lower = normalized.lower()
        top_level = normalized.split(".", 1)[0].strip()
        top_level_lower = top_level.lower()
        if top_level_lower in cls._AUTO_DEPENDENCY_LOCAL_MODULE_PREFIXES:
            return []
        stdlib_names = getattr(sys, "stdlib_module_names", set())
        if top_level in stdlib_names or top_level_lower in {
            str(item).strip().lower() for item in stdlib_names
        }:
            return []
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", normalized):
            return []
        if normalized_lower in cls._AUTO_DEPENDENCY_PACKAGE_MAP:
            return list(cls._AUTO_DEPENDENCY_PACKAGE_MAP[normalized_lower])
        if top_level_lower in cls._AUTO_DEPENDENCY_PACKAGE_MAP:
            return list(cls._AUTO_DEPENDENCY_PACKAGE_MAP[top_level_lower])
        return [top_level]

    @staticmethod
    def _build_dependency_install_command(package_specs: list[str]) -> list[str]:
        normalized_specs = [
            str(item).strip() for item in package_specs if str(item).strip()
        ]
        if not normalized_specs:
            return []
        return [
            "python",
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-input",
            *normalized_specs,
        ]

    def _maybe_auto_repair_missing_dependency_in_executor_session(
        self,
        *,
        run_id: str,
        artifact_scope_id: str,
        current_stage: str,
        executor_session_container_name: str,
        session_support_enabled: bool,
        docker_result: dict[str, Any],
        host_prompt_path: Path,
        host_final_output_path: Path,
        host_parsed_output_path: Path,
        host_stdout_path: Path,
        host_stderr_path: Path,
        logs_dir: Path,
        container_entrypoint: str,
        container_inner_command: list[str],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        summary = {
            "attempted": False,
            "completed": False,
            "events": [],
            "package_changes": [],
        }
        if (
            not session_support_enabled
            or not str(executor_session_container_name or "").strip()
            or not callable(getattr(self.docker_runner, "run_command_in_session", None))
            or host_final_output_path.exists()
        ):
            return dict(docker_result), summary

        prompt_text = self._safe_read_text(host_prompt_path)
        current_result = dict(docker_result) if isinstance(docker_result, dict) else {}
        attempted_modules: set[str] = set()
        package_changes: list[str] = []

        for repair_index in range(1, self._AUTO_DEPENDENCY_REPAIR_MAX_ATTEMPTS + 1):
            if host_final_output_path.exists():
                break
            missing_module = self._extract_missing_dependency_name_from_logs(
                stdout_path=host_stdout_path,
                stderr_path=host_stderr_path,
                attempted_modules=attempted_modules,
            )
            if not missing_module:
                break
            install_specs = self._resolve_dependency_install_specs(missing_module)
            if not install_specs:
                break
            attempted_modules.add(missing_module)
            summary["attempted"] = True

            pre_retry_stdout_path = logs_dir / (
                f"dependency_repair_{repair_index:02d}_pre_retry_stdout.txt"
            )
            pre_retry_stderr_path = logs_dir / (
                f"dependency_repair_{repair_index:02d}_pre_retry_stderr.txt"
            )
            if host_stdout_path.exists():
                self._persist_run_text(
                    pre_retry_stdout_path,
                    self._safe_read_text(host_stdout_path),
                    run_id=run_id,
                    artifact_scope_id=artifact_scope_id,
                )
            if host_stderr_path.exists():
                self._persist_run_text(
                    pre_retry_stderr_path,
                    self._safe_read_text(host_stderr_path),
                    run_id=run_id,
                    artifact_scope_id=artifact_scope_id,
                )

            install_stdout_path = logs_dir / (
                f"dependency_repair_{repair_index:02d}_install_stdout.txt"
            )
            install_stderr_path = logs_dir / (
                f"dependency_repair_{repair_index:02d}_install_stderr.txt"
            )
            install_command = self._build_dependency_install_command(install_specs)
            install_command_text = " ".join(install_command)
            install_result = self.docker_runner.run_command_in_session(
                container_name=executor_session_container_name,
                inner_command=install_command,
                timeout_seconds=min(
                    int(ExperimentConfig.CODEX_DOCKER_TIMEOUT_SECONDS or 900),
                    300,
                ),
                stdin_text=None,
                stdout_path=install_stdout_path,
                stderr_path=install_stderr_path,
                preserve_container_on_timeout=False,
            )
            install_result = (
                dict(install_result) if isinstance(install_result, dict) else {}
            )
            install_result["image"] = str(
                ExperimentConfig.CODEX_DOCKER_IMAGE or ""
            ).strip()
            event = {
                "repair_index": repair_index,
                "module_name": missing_module,
                "package_specs": list(install_specs),
                "install_command": install_command_text,
                "pre_retry_stdout_txt": str(pre_retry_stdout_path),
                "pre_retry_stderr_txt": str(pre_retry_stderr_path),
                "install_stdout_txt": str(install_stdout_path),
                "install_stderr_txt": str(install_stderr_path),
                "install_execution_status": str(
                    install_result.get("execution_status", "") or ""
                ).strip(),
                "install_exit_code": install_result.get("exit_code", None),
            }
            if str(install_result.get("execution_status", "") or "").strip() != "completed":
                current_result = install_result
                summary["events"].append(event)
                break

            if install_command_text not in package_changes:
                package_changes.append(install_command_text)
            self._remove_file_if_exists(host_final_output_path)
            self._remove_file_if_exists(host_parsed_output_path)
            rerun_result = self.docker_runner.run_command_in_session(
                container_name=executor_session_container_name,
                inner_command=[container_entrypoint, *container_inner_command],
                timeout_seconds=ExperimentConfig.CODEX_DOCKER_TIMEOUT_SECONDS,
                stdin_text=prompt_text,
                stdout_path=host_stdout_path,
                stderr_path=host_stderr_path,
                preserve_container_on_timeout=True,
            )
            current_result = dict(rerun_result) if isinstance(rerun_result, dict) else {}
            current_result["image"] = str(
                ExperimentConfig.CODEX_DOCKER_IMAGE or ""
            ).strip()
            event["rerun_execution_status"] = str(
                current_result.get("execution_status", "") or ""
            ).strip()
            event["rerun_exit_code"] = current_result.get("exit_code", None)
            event["rerun_stdout_txt"] = str(host_stdout_path)
            event["rerun_stderr_txt"] = str(host_stderr_path)
            summary["events"].append(event)

            if (
                str(current_result.get("execution_status", "") or "").strip() == "timeout"
                and not bool(
                    current_result.get("session_container_preserved_on_timeout", False)
                )
            ):
                self._cleanup_executor_stage_session(
                    run_id=run_id,
                    current_stage=current_stage,
                )

        summary["package_changes"] = list(package_changes)
        summary["completed"] = bool(summary["attempted"] and host_final_output_path.exists())
        return current_result, summary

    def _append_dependency_package_changes_to_run_manifests(
        self,
        *,
        run_id: str,
        artifact_scope_id: str,
        artifact_layout: dict[str, Any],
        dependency_auto_repair: dict[str, Any],
    ) -> None:
        package_changes = [
            str(item).strip()
            for item in dependency_auto_repair.get("package_changes", [])
            if str(item).strip()
        ] if isinstance(dependency_auto_repair.get("package_changes", []), list) else []
        if not package_changes:
            return
        target_paths: list[str] = []
        for path_map in (
            artifact_layout.get("canonical_host_paths", {}),
            artifact_layout.get("stage_local_host_paths", {}),
        ):
            if not isinstance(path_map, dict):
                continue
            candidate = str(path_map.get("run_manifest_json", "") or "").strip()
            if candidate and candidate not in target_paths:
                target_paths.append(candidate)
        for target_path in target_paths:
            payload = self._load_json_file(target_path)
            if not payload:
                continue
            existing_changes = [
                str(item).strip()
                for item in payload.get("package_changes", [])
                if str(item).strip()
            ] if isinstance(payload.get("package_changes", []), list) else []
            updated_changes = list(existing_changes)
            for change in package_changes:
                if change not in updated_changes:
                    updated_changes.append(change)
            payload["package_changes"] = updated_changes
            self._persist_run_json(
                target_path,
                payload,
                run_id=run_id,
                artifact_scope_id=artifact_scope_id,
            )

    def _build_host_synthesized_executor_output_payload(
        self,
        *,
        current_stage: str,
        artifact_scope_id: str,
        artifact_layout: dict[str, Any],
        run_manifest_payload: dict[str, Any],
        docker_result: dict[str, Any],
    ) -> dict[str, Any]:
        canonical_container_paths = (
            artifact_layout.get("canonical_container_paths", {})
            if isinstance(artifact_layout.get("canonical_container_paths", {}), dict)
            else {}
        )
        code_entrypoints = []
        if isinstance(run_manifest_payload.get("code_entrypoints", []), list):
            for item in run_manifest_payload.get("code_entrypoints", []):
                if isinstance(item, dict):
                    rendered = str(
                        item.get("path", "") or item.get("entrypoint", "") or item.get("command", "")
                    ).strip()
                else:
                    rendered = str(item).strip()
                if rendered:
                    code_entrypoints.append(rendered)
        execution_commands = [
            str(item).strip()
            for item in run_manifest_payload.get("execution_commands", [])
            if str(item).strip()
        ] if isinstance(run_manifest_payload.get("execution_commands", []), list) else []
        if not execution_commands and code_entrypoints:
            execution_commands = [
                f"python {code_entrypoints[0]}"
            ]
        validator_script = str(
            (
                run_manifest_payload.get("validation", {})
                if isinstance(run_manifest_payload.get("validation", {}), dict)
                else {}
            ).get("validator_script", "")
            or artifact_layout.get("validator_script_container_path", "")
            or ""
        ).strip()
        files_changed = list(dict.fromkeys([
            *code_entrypoints,
            *([validator_script] if validator_script else []),
        ]))
        limitations = [
            str(item).strip()
            for item in run_manifest_payload.get("limitations", [])
            if str(item).strip()
        ] if isinstance(run_manifest_payload.get("limitations", []), list) else []
        limitations.append(
            "Host synthesized this executor final output from ready artifacts after the executor timed out before structured JSON completion."
        )
        summary = (
            "Host reconstructed executor output from ready stage-owned artifacts "
            "after the container timed out before final structured JSON completion."
        )
        runtime_status = str(docker_result.get("execution_status", "") or "").strip()
        final_status = str(run_manifest_payload.get("final_status", "") or "").strip()
        if final_status:
            summary += f" Reported run_manifest.final_status={final_status}."
        if runtime_status:
            summary += f" Docker execution_status={runtime_status}."
        return {
            "schema_version": "codex_executor_output_v1",
            "stage_name": current_stage,
            "artifact_scope_id": artifact_scope_id,
            "execution_status": "completed",
            "summary": summary,
            "files_changed": files_changed,
            "commands_run": execution_commands,
            "artifacts": {
                "metrics_json": str(canonical_container_paths.get("metrics_json", "") or ""),
                "dataset_manifest_json": str(canonical_container_paths.get("dataset_manifest_json", "") or ""),
                "run_manifest_json": str(canonical_container_paths.get("run_manifest_json", "") or ""),
                "report_md": str(canonical_container_paths.get("report_md", "") or ""),
            },
            "metrics_observed": {},
            "dataset_provenance": {},
            "limitations": limitations,
            "requires_repair": False,
            "recommended_next_action": "host_validate_artifacts",
            "hypothesis_update_proposal": self._default_hypothesis_update_proposal_payload(),
        }

    def _maybe_synthesize_executor_output_from_ready_artifacts(
        self,
        *,
        current_stage: str,
        artifact_scope_id: str,
        docker_result: dict[str, Any],
        cli_validation: dict[str, Any],
        artifact_validation: dict[str, Any],
        artifact_layout: dict[str, Any],
        host_artifact_paths: dict[str, str],
        host_final_output_path: Path,
        host_parsed_output_path: Path,
        host_schema_path: Path,
        run_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if bool(cli_validation.get("schema_valid", False)):
            return cli_validation, self._load_json_file(host_parsed_output_path)
        if not bool(artifact_validation.get("ready", False)):
            return cli_validation, self._load_json_file(host_parsed_output_path)
        docker_status = str(docker_result.get("execution_status", "") or "").strip()
        validation_error = str(cli_validation.get("validation_error", "") or "").strip()
        if docker_status not in {"timeout", "failed"} and not validation_error.startswith(
            "final_output_"
        ):
            return cli_validation, self._load_json_file(host_parsed_output_path)
        run_manifest_payload = self._load_json_file(
            host_artifact_paths.get("run_manifest_json", "")
        )
        payload = self._build_host_synthesized_executor_output_payload(
            current_stage=current_stage,
            artifact_scope_id=artifact_scope_id,
            artifact_layout=artifact_layout,
            run_manifest_payload=run_manifest_payload,
            docker_result=docker_result,
        )
        self._persist_run_json(
            host_final_output_path,
            payload,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        self._persist_run_json(
            host_parsed_output_path,
            payload,
            run_id=run_id,
            artifact_scope_id=artifact_scope_id,
        )
        synthesized_validation = self.cli_runner.validate_existing_output(
            output_schema_path=host_schema_path,
            final_output_path=host_final_output_path,
            parsed_output_path=host_parsed_output_path,
        )
        synthesized_validation["host_synthesized"] = bool(
            synthesized_validation.get("schema_valid", False)
        )
        return synthesized_validation, payload

    def _build_artifact_probe(
        self,
        *,
        host_artifact_paths: dict[str, str],
        required_artifact_keys: tuple[str, ...],
        current_stage: str,
    ) -> dict[str, Any]:
        candidate_map = {
            key: [value]
            for key, value in host_artifact_paths.items()
            if key in required_artifact_keys and str(value).strip()
        }

        def _read_artifact_text(path_text: str) -> str:
            return Path(path_text).read_text(encoding="utf-8")

        probe = ArtifactValidator.probe_required_artifacts(
            _read_artifact_text,
            candidate_map=candidate_map,
            required_artifacts=required_artifact_keys,
            current_stage=current_stage,
        )
        return json.loads(json.dumps(probe))

    @staticmethod
    def _extract_objective_summary(
        objective_context: dict[str, Any],
        *,
        user_goal: str,
    ) -> str:
        if isinstance(objective_context, dict):
            for key in (
                "objective_summary",
                "summary",
                "goal",
                "objective",
            ):
                value = str(objective_context.get(key, "") or "").strip()
                if value:
                    return value
        return str(user_goal or "").strip()

    @staticmethod
    def _extract_executor_summary(
        *,
        executor_output_payload: dict[str, Any],
        cli_validation: dict[str, Any],
        dry_run: bool,
        skip_execution: bool,
    ) -> str:
        summary = str(executor_output_payload.get("summary", "") or "").strip()
        if summary:
            return summary
        if skip_execution:
            return "Execution was skipped; reviewer skeleton prepared from host context."
        if dry_run:
            return "Execution remained in dry-run mode; no live Codex executor output was produced."
        if bool(cli_validation.get("schema_valid", False)):
            return "Codex executor produced a schema-valid final output."
        return "Codex executor did not produce a schema-valid final output."

    @staticmethod
    def _reviewer_output_payload_semantically_valid(
        reviewer_output_payload: dict[str, Any],
    ) -> bool:
        if not isinstance(reviewer_output_payload, dict) or not reviewer_output_payload:
            return False
        verdict = str(reviewer_output_payload.get("verdict", "") or "").strip().lower()
        if verdict not in {"pass", "revise"}:
            return False
        if verdict != "revise":
            return True
        reasons = [
            str(item).strip()
            for item in reviewer_output_payload.get(
                "reasons",
                reviewer_output_payload.get("blocking_issues", []),
            )
            if str(item).strip()
        ]
        required_changes = [
            str(item).strip()
            for item in reviewer_output_payload.get("required_changes", [])
            if str(item).strip()
        ]
        return bool(reasons and required_changes)

    @staticmethod
    def _collect_log_excerpts(*paths: Any, limit: int = 8) -> list[str]:
        excerpts: list[str] = []
        for path in paths:
            candidate = Path(path)
            if not candidate.exists():
                continue
            try:
                lines = candidate.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            for line in lines:
                text = str(line or "").strip()
                if not text or text in excerpts:
                    continue
                excerpts.append(text[:1200])
                if len(excerpts) >= limit:
                    return excerpts
        return excerpts

    @staticmethod
    def _build_implementation_review(
        *,
        reviewer_output_payload: dict[str, Any],
        reviewer_status: str,
        review_attempt: int,
        reviewer_round_index: int,
        review_round_limit: int,
        requested_stage: str,
        artifact_layout: dict[str, Any],
        runtime_fingerprint: dict[str, Any] | None = None,
        artifact_validation: dict[str, Any] | None = None,
        validation_design_review: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if reviewer_status != "completed" or not reviewer_output_payload:
            return {}
        verdict = str(reviewer_output_payload.get("verdict", "") or "").strip().lower()
        if verdict not in {"pass", "revise"}:
            return {}
        normalized_limit = max(1, int(review_round_limit or 1))
        normalized_attempt = max(
            1,
            int(
                reviewer_output_payload.get(
                    "review_attempt",
                    review_attempt or reviewer_round_index or 1,
                )
                or 1
            ),
        )
        round_limit_reached = verdict == "revise" and normalized_attempt >= normalized_limit
        gate_status = "passed" if verdict == "pass" else (
            "exhausted" if round_limit_reached else "blocked"
        )
        reasons = [
            str(item).strip()
            for item in reviewer_output_payload.get(
                "reasons",
                reviewer_output_payload.get("blocking_issues", []),
            )
            if str(item).strip()
        ][:6]
        return {
            "findings_verdict": verdict,
            "verdict": verdict,
            "gate_status": gate_status,
            "summary": str(reviewer_output_payload.get("summary", "") or "").strip(),
            "review_source": "codex_reviewer",
            "origin_review_source": "codex_reviewer",
            "used_cached_result": False,
            "review_attempt": normalized_attempt,
            "max_rounds": normalized_limit,
            "round_limit_reached": round_limit_reached,
            "review_limit_reached": round_limit_reached,
            "policy": (
                "force_artifact_phase_after_round_limit"
                if gate_status == "exhausted"
                else ("review_gate_passed" if gate_status == "passed" else "block_stage_exit_until_revised")
            ),
            "reasons": reasons,
            "blocking_issues": list(reasons),
            "required_changes": [
                str(item).strip()
                for item in reviewer_output_payload.get("required_changes", [])
                if str(item).strip()
            ][:6],
            "entrypoints": [
                str(item).strip()
                for item in reviewer_output_payload.get("evidence_paths", [])
                if str(item).strip()
            ][:4],
            "evidence_paths": [
                str(item).strip()
                for item in reviewer_output_payload.get("evidence_paths", [])
                if str(item).strip()
            ][:6],
            "implementation_digest": hashlib.sha1(
                json.dumps(
                    {
                        "stage": requested_stage,
                        "artifact_scope_id": artifact_layout.get("artifact_scope_id", ""),
                        "verdict": verdict,
                        "summary": reviewer_output_payload.get("summary", ""),
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ).encode("utf-8")
            ).hexdigest()[:16],
            "review_facets": build_review_facets(
                reviewer_output_payload=reviewer_output_payload,
                runtime_fingerprint=runtime_fingerprint,
                artifact_validation=artifact_validation,
                validation_design_review=validation_design_review,
            ),
        }

    def _build_host_synthesized_reviewer_output_payload(
        self,
        *,
        requested_stage: str,
        reviewer_round_index: int,
        review_round_limit: int,
        reviewer_status: str,
        reviewer_cli_validation: dict[str, Any],
        heuristic_review: dict[str, Any],
    ) -> dict[str, Any]:
        verdict = str(heuristic_review.get("verdict", "") or "").strip().lower()
        if verdict not in {"pass", "revise"}:
            verdict = "revise"
        reasons = [
            str(item).strip()
            for item in heuristic_review.get(
                "reasons",
                heuristic_review.get("blocking_issues", []),
            )
            if str(item).strip()
        ][:6]
        required_changes = [
            str(item).strip()
            for item in heuristic_review.get("required_changes", [])
            if str(item).strip()
        ][:6]
        evidence_paths = [
            str(item).strip()
            for item in heuristic_review.get("evidence_paths", [])
            if str(item).strip()
        ][:8]
        inspected_artifacts = list(
            dict.fromkeys(
                [
                    *evidence_paths,
                    *[
                        str(item).strip()
                        for item in heuristic_review.get("entrypoints", [])
                        if str(item).strip()
                    ],
                ]
            )
        )[:8]
        validation_error = str(
            reviewer_cli_validation.get("validation_error", "") or ""
        ).strip()
        synthesis_reason = validation_error or str(reviewer_status or "").strip() or "reviewer_output_missing"
        synthesis_note = (
            "Host synthesized reviewer output from the local heuristic reviewer "
            f"after Codex reviewer output was unavailable ({synthesis_reason})."
        )
        summary = str(heuristic_review.get("summary", "") or "").strip() or synthesis_note
        reason_text = reasons[0] if reasons else summary
        blocked = verdict == "revise"
        round_limit_reached = bool(
            blocked and reviewer_round_index >= max(1, int(review_round_limit or 1))
        )
        return {
            "schema_version": "codex_reviewer_output_v1",
            "stage_name": str(requested_stage or "").strip() or "stage1_basic_validation",
            "verdict": verdict,
            "summary": summary,
            "reasons": reasons,
            "required_changes": required_changes,
            "evidence_paths": evidence_paths,
            "review_attempt": max(1, int(reviewer_round_index or 1)),
            "review_limit_reached": round_limit_reached,
            "blocking_issues": list(reasons),
            "inspected_artifacts": inspected_artifacts,
            "hypothesis_faithfulness": {
                "status": "blocked" if blocked else "passed",
                "reason": reason_text,
            },
            "stage_fit": {
                "status": "blocked" if blocked else "passed",
                "reason": reason_text,
            },
            "limitations": [synthesis_note],
        }

    def _maybe_synthesize_reviewer_output_from_host_review(
        self,
        *,
        requested_stage: str,
        run_id: str,
        hypothesis: str,
        latest_artifact_probe: dict[str, Any],
        latest_message: str,
        reviewer_status: str,
        reviewer_round_index: int,
        review_round_limit: int,
        reviewer_cli_validation: dict[str, Any],
        reviewer_final_output_path: Path,
        reviewer_parsed_output_path: Path,
        reviewer_schema_copy_path: Path,
        follow_up_context: Optional[dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if bool(reviewer_cli_validation.get("schema_valid", False)):
            return reviewer_cli_validation, self._load_json_file(reviewer_parsed_output_path)
        if not isinstance(latest_artifact_probe, dict) or not latest_artifact_probe:
            return reviewer_cli_validation, {}
        fallback_stage_state = self._build_previous_stage_state_for_requested_stage(
            current_stage=requested_stage,
            follow_up_context=follow_up_context,
        )
        if not isinstance(fallback_stage_state, dict):
            fallback_stage_state = {}
        fallback_stage_state = dict(fallback_stage_state)
        fallback_stage_state["current_stage"] = str(
            fallback_stage_state.get("current_stage", "") or requested_stage or "stage1_basic_validation"
        ).strip() or "stage1_basic_validation"
        if not str(fallback_stage_state.get("next_action", "") or "").strip():
            fallback_stage_state["next_action"] = "revise_hypothesis_faithful_implementation"

        reviewer = ImplementationFitReviewer(enable_llm=False)
        review_payload = reviewer._build_review_payload(
            adapter=self,
            run_id=run_id,
            hypothesis=hypothesis,
            current_stage=requested_stage,
            stage_state=fallback_stage_state,
            artifact_probe=latest_artifact_probe,
            latest_message=latest_message,
        )
        if not reviewer._should_review_stage(
            fallback_stage_state,
            requested_stage,
            review_payload=review_payload,
        ):
            return reviewer_cli_validation, {}

        heuristic_result = reviewer._run_heuristic_review(
            review_payload,
            review_attempt=max(1, int(reviewer_round_index or 1)),
            max_rounds=max(1, int(review_round_limit or 1)),
        )
        normalized_review = reviewer._normalize_result(
            heuristic_result,
            fallback=heuristic_result,
            review_payload=review_payload,
            review_attempt=max(1, int(reviewer_round_index or 1)),
            max_rounds=max(1, int(review_round_limit or 1)),
            review_source="host_heuristic_fallback",
        )
        synthesized_payload = self._build_host_synthesized_reviewer_output_payload(
            requested_stage=requested_stage,
            reviewer_round_index=reviewer_round_index,
            review_round_limit=review_round_limit,
            reviewer_status=reviewer_status,
            reviewer_cli_validation=reviewer_cli_validation,
            heuristic_review=normalized_review,
        )
        self._persist_run_json(
            reviewer_final_output_path,
            synthesized_payload,
            run_id=run_id,
            artifact_scope_id=str(
                latest_artifact_probe.get("artifact_scope_id", "") or ""
            ).strip(),
        )
        self._persist_run_json(
            reviewer_parsed_output_path,
            synthesized_payload,
            run_id=run_id,
            artifact_scope_id=str(
                latest_artifact_probe.get("artifact_scope_id", "") or ""
            ).strip(),
        )
        synthesized_validation = self.cli_runner.validate_existing_output(
            output_schema_path=reviewer_schema_copy_path,
            final_output_path=reviewer_final_output_path,
            parsed_output_path=reviewer_parsed_output_path,
        )
        synthesized_validation["host_synthesized"] = bool(
            synthesized_validation.get("schema_valid", False)
        )
        return synthesized_validation, synthesized_payload

    @staticmethod
    def _resolve_review_gate_next_action(
        *,
        implementation_review: dict[str, Any],
        artifact_validation: dict[str, Any],
        fallback_action: str,
    ) -> str:
        if not implementation_review:
            return str(fallback_action or "").strip()
        gate_status = str(implementation_review.get("gate_status", "") or "").strip().lower()
        if gate_status == "blocked":
            return "revise_hypothesis_faithful_implementation"
        if gate_status in {"passed", "exhausted"} and bool(artifact_validation.get("ready", False)):
            return "prepare_codex_execution_follow_up"
        return str(fallback_action or "").strip()

    @staticmethod
    def _resolve_host_next_action(
        *,
        experiment_stage_state: dict[str, Any],
        review_gate_next_action: str,
        fallback_action: str,
    ) -> str:
        stage_state = experiment_stage_state if isinstance(experiment_stage_state, dict) else {}
        stage_state_action = str(stage_state.get("next_action", "") or "").strip()
        if bool(stage_state.get("stage_transition_candidate", False)) and stage_state_action:
            return stage_state_action
        if str(review_gate_next_action or "").strip():
            return str(review_gate_next_action or "").strip()
        if stage_state_action:
            return stage_state_action
        return str(fallback_action or "").strip()

    @staticmethod
    def _build_codex_supervision_state(
        *,
        current_stage: str,
        implementation_review: dict[str, Any],
        reviewer_round_index: int,
    ) -> dict[str, Any]:
        if not implementation_review:
            return {}
        normalized_round_idx = max(
            1,
            int(
                implementation_review.get("review_attempt", reviewer_round_index or 1) or 1
            ),
        )
        supervision_state = {
            "implementation_fit_review": {
                "max_rounds": int(implementation_review.get("max_rounds", 0) or 0),
                "stages": {
                    current_stage: {
                        "latest_result": deepcopy(implementation_review),
                    }
                },
            }
        }
        SupervisionEngine.transition_phase(
            supervision_state,
            phase="implementation_review",
            round_idx=normalized_round_idx,
            reason="codex_reviewer_result_committed",
            stage_name=current_stage,
        )
        record_review_feedback_dispatch(
            supervision_state,
            current_stage=current_stage,
            round_idx=normalized_round_idx,
        )
        return supervision_state

    def _build_experiment_stage_state_after_review(
        self,
        *,
        current_stage: str,
        latest_artifact_probe: dict[str, Any],
        implementation_review: dict[str, Any],
        stage_phase_sequence: dict[str, Any],
        validation_design_review: Optional[dict[str, Any]] = None,
        runtime_fingerprint: Optional[dict[str, Any]] = None,
        follow_up_context: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        if not implementation_review:
            return {
                "current_stage": current_stage,
                "artifact_scope_id": str(latest_artifact_probe.get("artifact_scope_id", "") or "").strip(),
                "next_action": "launch_codex_reviewer",
            }
        return ExperimentStateMachine.assess_stage_state(
            artifact_probe=latest_artifact_probe,
            latest_message=str(implementation_review.get("summary", "") or "").strip(),
            all_errors=[],
            dataset_selection={"status": "completed", "current_source": "ai4s_datasets"},
            domain="unknown",
            requested_stage=current_stage,
            previous_stage_state=self._build_previous_stage_state_for_requested_stage(
                current_stage=current_stage,
                follow_up_context=follow_up_context,
            ),
            implementation_review=implementation_review,
            stage_phase_sequence=stage_phase_sequence,
            validation_design_review=validation_design_review,
            runtime_fingerprint=runtime_fingerprint,
        )

    @staticmethod
    def _build_failure_taxonomy(
        *,
        skip_execution: bool,
        dry_run: bool,
        current_stage: str,
        docker_result: dict[str, Any],
        cli_validation: dict[str, Any],
        artifact_probe: dict[str, Any],
        artifact_validation: dict[str, Any],
    ) -> dict[str, Any]:
        docker_status = str(
            docker_result.get("execution_status", "unknown") or "unknown"
        ).strip()
        cli_status = str(
            cli_validation.get("execution_status", "unknown") or "unknown"
        ).strip()
        cli_validation_error = str(
            cli_validation.get("validation_error", "") or ""
        ).strip()
        probe_missing = [
            str(item).strip()
            for item in artifact_probe.get("missing", [])
            if str(item).strip()
        ] if isinstance(artifact_probe.get("missing", []), list) else []
        probe_invalid = [
            str(item).strip()
            for item in artifact_probe.get("invalid", [])
            if str(item).strip()
        ] if isinstance(artifact_probe.get("invalid", []), list) else []
        validation_missing = [
            str(item).strip()
            for item in artifact_validation.get("missing", [])
            if str(item).strip()
        ] if isinstance(artifact_validation.get("missing", []), list) else []
        validation_invalid = [
            str(item).strip()
            for item in artifact_validation.get("invalid", [])
            if str(item).strip()
        ] if isinstance(artifact_validation.get("invalid", []), list) else []
        schema_errors = [
            str(item).strip()
            for item in artifact_validation.get("schema_errors", [])
            if str(item).strip()
        ] if isinstance(artifact_validation.get("schema_errors", []), list) else []

        base = {
            "schema_version": "codex_failure_taxonomy_v1",
            "provider": "codex",
            "current_stage": current_stage,
            "status_bucket": "ready",
            "has_failure": False,
            "failure_type": "",
            "failure_stage": "",
            "failure_reason": "",
            "host_next_action": "launch_codex_reviewer",
            "summary": "Executor completed and artifacts are ready for reviewer-side handling.",
            "blocking_issues": [],
            "missing_artifacts": probe_missing or validation_missing,
            "invalid_artifacts": probe_invalid or validation_invalid,
            "runtime_status": docker_status,
            "cli_execution_status": cli_status,
            "artifact_probe_ready": bool(artifact_probe.get("ready", False)),
            "artifact_validation_ready": bool(artifact_validation.get("ready", False)),
        }

        if skip_execution:
            return {
                **base,
                "status_bucket": "skipped",
                "host_next_action": "prepare_codex_execution_follow_up",
                "summary": "Execution was skipped; host should decide whether to launch a live Codex run.",
            }
        if dry_run:
            return {
                **base,
                "status_bucket": "dry_run",
                "host_next_action": "prepare_codex_execution_follow_up",
                "summary": "Execution stayed in dry-run mode; host should launch a live Codex run before reviewer or artifact gates.",
            }

        if (
            docker_status in {"timeout", "failed"}
            and bool(cli_validation.get("schema_valid", False))
            and bool(artifact_validation.get("ready", False))
        ):
            return {
                **base,
                "host_next_action": "launch_codex_reviewer",
                "summary": (
                    "Host recovered a schema-valid executor output from ready artifacts "
                    "after the executor runtime timed out."
                ),
                "blocking_issues": [],
            }

        if (
            docker_status == "timeout"
            and bool(artifact_validation.get("ready", False))
            and not bool(cli_validation.get("schema_valid", False))
        ):
            reason = "cli_schema_invalid_after_artifact_ready_timeout"
            if cli_validation_error.startswith("final_output_missing"):
                reason = "cli_final_output_missing_after_artifact_ready_timeout"
            elif cli_validation_error.startswith("final_output_not_json"):
                reason = "cli_output_not_json_after_artifact_ready_timeout"
            blocking_issues = [
                item
                for item in [
                    f"docker_execution_status:{docker_status}",
                    cli_validation_error,
                    f"cli_execution_status:{cli_status}",
                    "artifact_validation_ready:true",
                ]
                if item
            ]
            return {
                **base,
                "status_bucket": "execution_contract_failure",
                "has_failure": True,
                "failure_type": "execution_contract_failure",
                "failure_stage": "execution_contract",
                "failure_reason": reason,
                "host_next_action": "repair_codex_execution_contract",
                "summary": (
                    "Codex executor produced usable artifacts, but the structured final output "
                    "did not arrive before the container timeout."
                ),
                "blocking_issues": blocking_issues,
            }

        if docker_status in {"timeout", "failed"}:
            reason = "docker_timeout" if docker_status == "timeout" else "docker_execution_failed"
            blocking_issues = [f"docker_execution_status:{docker_status}"]
            return {
                **base,
                "status_bucket": "runtime_failure",
                "has_failure": True,
                "failure_type": "runtime_failure",
                "failure_stage": "execution_runtime",
                "failure_reason": reason,
                "host_next_action": "inspect_codex_runtime_failure",
                "summary": "Codex executor did not complete a usable containerized run.",
                "blocking_issues": blocking_issues,
            }

        if not bool(cli_validation.get("schema_valid", False)):
            reason = "cli_schema_invalid"
            if cli_validation_error.startswith("final_output_missing"):
                reason = "cli_final_output_missing"
            elif cli_validation_error.startswith("final_output_not_json"):
                reason = "cli_output_not_json"
            blocking_issues = [item for item in [cli_validation_error, f"cli_execution_status:{cli_status}"] if item]
            return {
                **base,
                "status_bucket": "execution_contract_failure",
                "has_failure": True,
                "failure_type": "execution_contract_failure",
                "failure_stage": "execution_contract",
                "failure_reason": reason,
                "host_next_action": "repair_codex_execution_contract",
                "summary": "Codex executor did not produce a host-acceptable structured final output.",
                "blocking_issues": blocking_issues,
            }

        metrics_nonempty = bool(artifact_validation.get("metrics_nonempty", False))
        metric_only_failure = (
            not metrics_nonempty
            and not validation_missing
            and set(validation_invalid).issubset({"metrics_json"})
        )
        if metric_only_failure:
            return {
                **base,
                "status_bucket": "metric_validation_failure",
                "has_failure": True,
                "failure_type": "metric_validation_failure",
                "failure_stage": "metrics_contract",
                "failure_reason": "artifact_validation_missing_numeric_metrics",
                "host_next_action": "repair_stage_artifacts",
                "summary": "Artifacts exist but the metrics contract is not yet satisfied.",
                "blocking_issues": [
                    "metrics_nonempty:false",
                    *schema_errors,
                ],
            }

        if not bool(artifact_probe.get("ready", False)) or not bool(
            artifact_validation.get("ready", False)
        ):
            if probe_missing or validation_missing:
                reason = "artifact_probe_missing_required_artifacts"
            elif probe_invalid or validation_invalid:
                reason = "artifact_probe_invalid_artifacts"
            elif schema_errors:
                reason = "artifact_validation_schema_errors"
            else:
                reason = "artifact_validation_not_ready"
            blocking_issues = [
                *[f"missing_artifact:{item}" for item in (probe_missing or validation_missing)],
                *[f"invalid_artifact:{item}" for item in (probe_invalid or validation_invalid)],
                *schema_errors,
            ]
            return {
                **base,
                "status_bucket": "artifact_validation_failure",
                "has_failure": True,
                "failure_type": "artifact_validation_failure",
                "failure_stage": "artifact_contract",
                "failure_reason": reason,
                "host_next_action": "repair_stage_artifacts",
                "summary": "Structured output exists, but the artifact contract is still incomplete or invalid.",
                "blocking_issues": blocking_issues,
            }

        return base

    @staticmethod
    def _should_prefer_host_transition_truth_over_runtime_failure(
        *,
        failure_taxonomy: dict[str, Any],
        artifact_validation: dict[str, Any],
        reviewer_verdict: str,
        host_transition_gate: dict[str, Any],
    ) -> bool:
        if not isinstance(failure_taxonomy, dict):
            return False
        if str(failure_taxonomy.get("failure_type", "") or "").strip() != "runtime_failure":
            return False
        if not bool((artifact_validation or {}).get("ready", False)):
            return False
        if str(reviewer_verdict or "").strip().lower() not in {"pass", "passed"}:
            return False
        gate = host_transition_gate if isinstance(host_transition_gate, dict) else {}
        return bool(
            str(gate.get("gate_status", "") or "").strip().lower() == "ready"
            and bool(gate.get("stage_transition_candidate", False))
            and str(gate.get("next_action", "") or "").strip()
        )

    @staticmethod
    def _build_reconciled_transition_ready_failure_taxonomy(
        *,
        failure_taxonomy: dict[str, Any],
        host_transition_gate: dict[str, Any],
    ) -> dict[str, Any]:
        base = dict(failure_taxonomy) if isinstance(failure_taxonomy, dict) else {}
        gate = host_transition_gate if isinstance(host_transition_gate, dict) else {}
        base.update(
            {
                "status_bucket": "ready",
                "has_failure": False,
                "failure_type": "",
                "failure_stage": "",
                "failure_reason": "",
                "host_next_action": str(
                    gate.get("next_action", "")
                    or base.get("host_next_action", "")
                    or ""
                ).strip(),
                "summary": (
                    "Executor artifacts, reviewer output, and host transition gate are ready; "
                    "prefer host-owned transition truth over stale runtime timeout classification."
                ),
                "blocking_issues": [],
            }
        )
        return base
