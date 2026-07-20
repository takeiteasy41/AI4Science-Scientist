from __future__ import annotations

import json
import shutil
from copy import deepcopy
from pathlib import Path
from typing import Any

from core.atomic_persistence import atomic_write_json, atomic_write_text
from core.stage1_dataset_slice import (
    build_stage1_dataset_access_policy,
    build_stage1_dataset_slice_plan,
)
from core.experiment_validation_design import summarize_validation_design_review


def _resolve_project_root(project_root: Any | None = None) -> Path:
    if project_root is None:
        return Path(__file__).resolve().parents[1]
    return Path(project_root).resolve()


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _truncate_text(value: Any, *, limit: int = 1200) -> str:
    text = _normalize_text(value)
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)] + "..."


def _normalize_text_list(value: Any, *, limit: int | None = None) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized = [str(item).strip() for item in value if str(item).strip()]
    if limit is not None:
        return normalized[:limit]
    return normalized


def _build_stage1_critical_constraints(
    stage1_dataset_slice_plan: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(stage1_dataset_slice_plan, dict) or not stage1_dataset_slice_plan:
        return {}
    execution_budget = (
        stage1_dataset_slice_plan.get("execution_budget", {})
        if isinstance(stage1_dataset_slice_plan.get("execution_budget", {}), dict)
        else {}
    )
    exact_slice_selection = (
        stage1_dataset_slice_plan.get("exact_slice_selection", {})
        if isinstance(stage1_dataset_slice_plan.get("exact_slice_selection", {}), dict)
        else {}
    )
    remote_fallback_policy = (
        stage1_dataset_slice_plan.get("remote_fallback_policy", {})
        if isinstance(stage1_dataset_slice_plan.get("remote_fallback_policy", {}), dict)
        else {}
    )
    selected_paths = _normalize_text_list(
        exact_slice_selection.get("selected_paths", []),
        limit=8,
    )
    max_training_epochs = int(execution_budget.get("max_training_epochs", 0) or 0)
    max_model_variants = int(execution_budget.get("max_model_variants", 0) or 0)
    restricted_model_network_allowed = bool(
        remote_fallback_policy.get("restricted_model_network_allowed", False)
    )
    allowed_model_source_families = _normalize_text_list(
        remote_fallback_policy.get("allowed_model_source_families", []),
        limit=4,
    )
    public_pretrained_backbone_cache_root = _normalize_text(
        remote_fallback_policy.get("public_pretrained_backbone_cache_root", "")
    )
    public_pretrained_backbone_provider_roots = (
        remote_fallback_policy.get("public_pretrained_backbone_provider_roots", {})
        if isinstance(
            remote_fallback_policy.get("public_pretrained_backbone_provider_roots", {}),
            dict,
        )
        else {}
    )
    allowed_public_pretrained_backbone_model_ids = _normalize_text_list(
        remote_fallback_policy.get(
            "allowed_public_pretrained_backbone_model_ids",
            [],
        ),
        limit=8,
    )
    hard_limits_summary: list[str] = []
    if selected_paths:
        hard_limits_summary.append(
            "Use exactly these Stage 1 files and no broader local subset: "
            + ", ".join(selected_paths)
        )
    else:
        hard_limits_summary.append(
            "Use only the exact Stage 1 dataset slice frozen by the host."
        )
    if max_training_epochs > 0:
        hard_limits_summary.append(
            f"Never exceed {max_training_epochs} training epochs in any single model path."
        )
    if max_model_variants > 0:
        hard_limits_summary.append(
            f"Never exceed {max_model_variants} model variants in Stage 1."
        )
    if execution_budget.get("allow_cross_validation", False) is False:
        hard_limits_summary.append("Cross-validation is forbidden in Stage 1.")
    if execution_budget.get("allow_multi_model_ablation", False) is False:
        hard_limits_summary.append("Multi-model ablations are forbidden in Stage 1.")
    if execution_budget.get("allow_large_training_sweeps", False) is False:
        hard_limits_summary.append("Large training sweeps are forbidden in Stage 1.")
    if restricted_model_network_allowed:
        if allowed_model_source_families:
            hard_limits_summary.append(
                "If the required pretrained backbone is missing locally, bootstrap it only from approved official model sources: "
                + ", ".join(allowed_model_source_families)
                + "."
            )
        else:
            hard_limits_summary.append(
                "If the required pretrained backbone is missing locally, use only the approved restricted bootstrap path before retrying Stage 1 scientific execution."
            )
    if public_pretrained_backbone_cache_root:
        hard_limits_summary.append(
            "Use the shared public pretrained backbone cache root at "
            + public_pretrained_backbone_cache_root
            + " for approved backbone bootstrap artifacts."
        )
    if allowed_public_pretrained_backbone_model_ids:
        hard_limits_summary.append(
            "Only these shared public backbone ids are approved for Stage 1 bootstrap: "
            + ", ".join(allowed_public_pretrained_backbone_model_ids)
            + "."
        )
    hard_limits_summary.append(
        "Keep run-scoped checkpoints and generated artifacts out of the shared public backbone cache."
    )
    hard_limits_summary.append(
        "Do not end Stage 1 with checkpoint-readiness probing alone."
    )
    return {
        "constraint_mode": "host_hard_limits",
        "read_this_first": True,
        "max_training_epochs": max_training_epochs,
        "max_model_variants": max_model_variants,
        "max_new_python_files": int(execution_budget.get("max_new_python_files", 0) or 0),
        "max_validator_runs": int(execution_budget.get("max_validator_runs", 0) or 0),
        "selected_paths": selected_paths,
        "selected_path_count": len(selected_paths),
        "allow_cross_validation": bool(
            execution_budget.get("allow_cross_validation", False)
        ),
        "allow_multi_model_ablation": bool(
            execution_budget.get("allow_multi_model_ablation", False)
        ),
        "allow_large_training_sweeps": bool(
            execution_budget.get("allow_large_training_sweeps", False)
        ),
        "restricted_model_network_allowed": restricted_model_network_allowed,
        "allowed_model_source_families": allowed_model_source_families,
        "public_pretrained_backbone_cache_root": public_pretrained_backbone_cache_root,
        "public_pretrained_backbone_provider_roots": deepcopy(
            public_pretrained_backbone_provider_roots
        ),
        "allowed_public_pretrained_backbone_model_ids": (
            allowed_public_pretrained_backbone_model_ids
        ),
        "must_keep_run_scoped_checkpoints_outside_public_cache": True,
        "must_not_end_on_checkpoint_probe": True,
        "hard_limits_summary": hard_limits_summary,
    }


def _skill_dir(project_root: Path, skill_name: str) -> Path:
    return project_root / "codex_skills" / skill_name


def _write_markdown(path: Path, text: str) -> str:
    return atomic_write_text(path, str(text or "").strip() + "\n", encoding="utf-8")


class CodexSkillPackBuilder:
    def __init__(self, *, project_root: Any | None = None) -> None:
        self.project_root = _resolve_project_root(project_root)
        self.generic_skill_root = self.project_root / "codex_skills"

    def build_executor_skill_pack(
        self,
        skill_instance_dir: Any,
        *,
        current_stage_context: dict[str, Any] | None = None,
        input_package: dict[str, Any] | None = None,
        prior_stage_summary: dict[str, Any] | None = None,
        benchmark_evidence_bundle: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        target_root = Path(skill_instance_dir).resolve()
        target_root.mkdir(parents=True, exist_ok=True)

        copied_generic_skills = self._copy_generic_skills(
            target_root,
            skill_names=("ai4s-experiment-executor", "ai4s-artifact-contract"),
        )

        normalized_stage_context = (
            current_stage_context if isinstance(current_stage_context, dict) else {}
        )
        normalized_input_package = (
            input_package if isinstance(input_package, dict) else {}
        )
        normalized_prior_stage_summary = (
            prior_stage_summary if isinstance(prior_stage_summary, dict) else {}
        )
        normalized_benchmark_evidence = (
            benchmark_evidence_bundle if isinstance(benchmark_evidence_bundle, dict) else {}
        )
        reference_payloads = self.build_executor_reference_payloads(
            current_stage_context=normalized_stage_context,
            input_package=normalized_input_package,
            prior_stage_summary=normalized_prior_stage_summary,
            benchmark_evidence_bundle=normalized_benchmark_evidence,
        )

        run_skill_root = target_root / "ai4s-current-run"
        references_dir = run_skill_root / "references"
        references_dir.mkdir(parents=True, exist_ok=True)

        _write_markdown(
            run_skill_root / "SKILL.md",
            "\n".join(
                [
                    "---",
                    "name: ai4s-current-run",
                    "description: Run-local experiment-validation context for the active Codex executor run. Use when the executor needs the current hypothesis, stage context, dataset policy, benchmark evidence, follow-up target, or prior-stage summary for this run only.",
                    "---",
                    "",
                    "# AI4S Current Run",
                    "",
                    "Read `references/executor_brief.json` first.",
                    "Treat the `critical_constraints` block inside `references/executor_brief.json` as host-enforced limits.",
                    "Read `references/stage_context.json` only for compact host runtime context.",
                    "Read `references/stage_handoff.json` second for the host-selected carryover snapshot.",
                    "Read `references/validation_design_review.json` for the host-owned validation design and method contract.",
                    "Read `references/hypothesis.md` for the scientific claim.",
                    "Read `references/objective.md` for the host objective summary.",
                    "Read `references/runtime_fingerprint_contract.json` before writing runtime fingerprint candidate data.",
                    "Read `references/follow_up_experiment_plan.json` when the host has supplied a continuation target.",
                    "Read `references/stage1_dataset_slice_plan.json` when the active stage is Stage 1.",
                    "Read `references/dataset_access_policy.json` before any remote dataset action.",
                    "Do not treat any run-local reference as host-owned phase truth.",
                ]
            ),
        )

        atomic_write_json(
            references_dir / "stage_context.json",
            reference_payloads["stage_context"],
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "current_stage_context.json",
            reference_payloads["stage_context"],
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "stage_runtime_config.json",
            reference_payloads["stage_runtime_config"],
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "validation_design_review.json",
            reference_payloads["validation_design_review"],
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "runtime_fingerprint_contract.json",
            reference_payloads["runtime_fingerprint_contract"],
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "input_package.json",
            reference_payloads["input_package"],
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "executor_brief.json",
            reference_payloads["executor_brief"],
            sort_keys=False,
        )
        atomic_write_json(
            references_dir / "dataset_policy.json",
            reference_payloads["dataset_policy"],
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "dataset_access_policy.json",
            reference_payloads["dataset_access_policy"],
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "follow_up_experiment_plan.json",
            self._extract_follow_up_plan(
                normalized_stage_context=normalized_stage_context,
                normalized_input_package=normalized_input_package,
            ),
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "stage_handoff.json",
            reference_payloads["stage_handoff"],
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "prior_stage_summary.json",
            reference_payloads["prior_stage_summary"],
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "benchmark_evidence.json",
            reference_payloads["benchmark_evidence"],
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "dataset_registry_snapshot.json",
            reference_payloads["dataset_registry_snapshot"],
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "stage1_dataset_slice_plan.json",
            reference_payloads["stage1_dataset_slice_plan"],
            sort_keys=True,
        )
        _write_markdown(
            references_dir / "hypothesis.md",
            _normalize_text(normalized_stage_context.get("hypothesis", "")) or "N/A",
        )
        _write_markdown(
            references_dir / "objective.md",
            _normalize_text(
                (
                    normalized_stage_context.get("objective_context", {})
                    if isinstance(normalized_stage_context.get("objective_context", {}), dict)
                    else {}
                ).get("summary", "")
            )
            or "N/A",
        )

        return {
            "generic_skills": copied_generic_skills,
            "run_skill_dir": str(run_skill_root),
            "references_dir": str(references_dir),
            "reference_payloads": reference_payloads,
        }

    def build_reviewer_skill_pack(
        self,
        skill_instance_dir: Any,
        *,
        reviewer_input_package: dict[str, Any] | None = None,
        current_stage_context: dict[str, Any] | None = None,
        artifact_validation_summary: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        target_root = Path(skill_instance_dir).resolve()
        target_root.mkdir(parents=True, exist_ok=True)

        copied_generic_skills = self._copy_generic_skills(
            target_root,
            skill_names=("ai4s-implementation-reviewer", "ai4s-artifact-contract"),
        )

        normalized_reviewer_input = (
            reviewer_input_package if isinstance(reviewer_input_package, dict) else {}
        )
        normalized_stage_context = (
            current_stage_context if isinstance(current_stage_context, dict) else {}
        )
        normalized_artifact_validation_summary = (
            artifact_validation_summary
            if isinstance(artifact_validation_summary, dict)
            else {}
        )
        compact_stage_context = self.build_executor_reference_payloads(
            current_stage_context=normalized_stage_context,
            input_package={},
            prior_stage_summary={},
            benchmark_evidence_bundle={},
        )["stage_context"]

        review_skill_root = target_root / "ai4s-current-review"
        references_dir = review_skill_root / "references"
        references_dir.mkdir(parents=True, exist_ok=True)

        _write_markdown(
            review_skill_root / "SKILL.md",
            "\n".join(
                [
                    "---",
                    "name: ai4s-current-review",
                    "description: Run-local review context for the active Codex implementation-review pass. Use when the reviewer needs the current reviewer input package, stage context, artifact-validation summary, executor summary, or selected log excerpts for this review only.",
                    "---",
                    "",
                    "# AI4S Current Review",
                    "",
                    "Read `references/reviewer_input_package.json` first.",
                    "Read `references/stage_context.json` for host runtime context.",
                    "Read `references/validation_design_review.json` for the host-owned method contract and claimability policy.",
                    "Read `references/runtime_fingerprint.json` for host-normalized runtime identity when available.",
                    "Read `references/artifact_validation_summary.json` for validator-facing artifact status.",
                    "Use `references/selected_log_excerpts.md` only as supporting evidence.",
                    "Do not infer hidden executor state beyond the host-provided review inputs.",
                ]
            ),
        )

        atomic_write_json(
            references_dir / "reviewer_input_package.json",
            normalized_reviewer_input,
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "stage_context.json",
            compact_stage_context,
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "current_stage_context.json",
            compact_stage_context,
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "artifact_validation_summary.json",
            normalized_artifact_validation_summary,
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "validation_design_review.json",
            (
                normalized_reviewer_input.get("validation_design_review", {})
                if isinstance(normalized_reviewer_input.get("validation_design_review", {}), dict)
                else {}
            ),
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "runtime_fingerprint.json",
            (
                normalized_reviewer_input.get("runtime_fingerprint", {})
                if isinstance(normalized_reviewer_input.get("runtime_fingerprint", {}), dict)
                else {}
            ),
            sort_keys=True,
        )
        atomic_write_json(
            references_dir / "executor_summary.json",
            {
                "executor_summary": _normalize_text(
                    normalized_reviewer_input.get("executor_summary", "")
                ),
                "commands_run_summary": (
                    normalized_reviewer_input.get("commands_run_summary", [])
                    if isinstance(
                        normalized_reviewer_input.get("commands_run_summary", []), list
                    )
                    else []
                ),
            },
            sort_keys=True,
        )
        _write_markdown(
            references_dir / "selected_log_excerpts.md",
            "\n".join(
                str(item).strip()
                for item in normalized_reviewer_input.get("selected_log_excerpts", [])
                if str(item).strip()
            )
            or "N/A",
        )

        return {
            "generic_skills": copied_generic_skills,
            "review_skill_dir": str(review_skill_root),
            "references_dir": str(references_dir),
        }

    def _copy_generic_skills(
        self,
        target_root: Path,
        *,
        skill_names: tuple[str, ...],
    ) -> list[str]:
        copied: list[str] = []
        for skill_name in skill_names:
            source_dir = _skill_dir(self.project_root, skill_name)
            if not source_dir.exists():
                raise FileNotFoundError(
                    f"Missing generic Codex skill directory: {source_dir}"
                )
            destination_dir = target_root / skill_name
            if destination_dir.exists():
                shutil.rmtree(destination_dir)
            shutil.copytree(source_dir, destination_dir)
            copied.append(str(destination_dir))
        return copied

    def build_executor_reference_payloads(
        self,
        *,
        current_stage_context: dict[str, Any] | None = None,
        input_package: dict[str, Any] | None = None,
        prior_stage_summary: dict[str, Any] | None = None,
        benchmark_evidence_bundle: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        normalized_stage_context = (
            current_stage_context if isinstance(current_stage_context, dict) else {}
        )
        normalized_input_package = (
            input_package if isinstance(input_package, dict) else {}
        )
        normalized_prior_stage_summary = (
            prior_stage_summary if isinstance(prior_stage_summary, dict) else {}
        )
        normalized_benchmark_evidence = (
            benchmark_evidence_bundle if isinstance(benchmark_evidence_bundle, dict) else {}
        )
        stage_runtime_config = (
            normalized_stage_context.get("stage_runtime_config", {})
            if isinstance(normalized_stage_context.get("stage_runtime_config", {}), dict)
            else {}
        )
        validation_design_review = (
            normalized_stage_context.get("validation_design_review", {})
            if isinstance(normalized_stage_context.get("validation_design_review", {}), dict)
            else {}
        )
        runtime_fingerprint_contract = (
            normalized_stage_context.get("runtime_fingerprint_contract", {})
            if isinstance(normalized_stage_context.get("runtime_fingerprint_contract", {}), dict)
            else {}
        )
        current_stage = _normalize_text(
            normalized_stage_context.get("current_stage", "")
        ) or _normalize_text(stage_runtime_config.get("stage", ""))
        domain = _normalize_text(normalized_stage_context.get("domain", ""))
        dataset_access_policy = (
            normalized_stage_context.get("dataset_access_policy", {})
            if isinstance(normalized_stage_context.get("dataset_access_policy", {}), dict)
            and normalized_stage_context.get("dataset_access_policy", {})
            else build_stage1_dataset_access_policy(project_root=self.project_root)
        )
        stage1_dataset_slice_plan = (
            normalized_stage_context.get("stage1_dataset_slice_plan", {})
            if isinstance(normalized_stage_context.get("stage1_dataset_slice_plan", {}), dict)
            and normalized_stage_context.get("stage1_dataset_slice_plan", {})
            else (
                build_stage1_dataset_slice_plan(
                    domain=domain,
                    benchmark_evidence_bundle=normalized_benchmark_evidence,
                    project_root=self.project_root,
                )
                if current_stage == "stage1_basic_validation"
                else {}
            )
        )
        stage1_execution_budget = (
            stage1_dataset_slice_plan.get("execution_budget", {})
            if isinstance(stage1_dataset_slice_plan, dict)
            else {}
        )
        stage1_critical_constraints = (
            _build_stage1_critical_constraints(stage1_dataset_slice_plan)
            if current_stage == "stage1_basic_validation"
            else {}
        )
        compact_stage_runtime = {
            "stage": _normalize_text(stage_runtime_config.get("stage", current_stage)),
            "artifact_scope_id": _normalize_text(
                stage_runtime_config.get(
                    "artifact_scope_id",
                    normalized_stage_context.get("artifact_scope_id", ""),
                )
            ),
            "stage_goal": _normalize_text(
                (
                    stage_runtime_config.get("stage_requirement", {})
                    if isinstance(stage_runtime_config.get("stage_requirement", {}), dict)
                    else {}
                ).get("contract", {}).get("goal", "")
                if isinstance(
                    (
                        stage_runtime_config.get("stage_requirement", {})
                        if isinstance(stage_runtime_config.get("stage_requirement", {}), dict)
                        else {}
                    ).get("contract", {}),
                    dict,
                )
                else ""
            ),
            "required_artifact_keys": list(
                (
                    stage_runtime_config.get("artifact_schema", {})
                    if isinstance(stage_runtime_config.get("artifact_schema", {}), dict)
                    else {}
                ).get("required_artifact_keys", [])
            ),
            "stage_artifact_dir": _normalize_text(
                (
                    stage_runtime_config.get("artifact_schema", {})
                    if isinstance(stage_runtime_config.get("artifact_schema", {}), dict)
                    else {}
                ).get("stage_artifact_dir", "")
            ),
            "stage_generated_dir": _normalize_text(
                (
                    stage_runtime_config.get("artifact_schema", {})
                    if isinstance(stage_runtime_config.get("artifact_schema", {}), dict)
                    else {}
                ).get("stage_generated_dir", "")
            ),
            "validator_script_path": _normalize_text(
                (
                    stage_runtime_config.get("artifact_schema", {})
                    if isinstance(stage_runtime_config.get("artifact_schema", {}), dict)
                    else {}
                ).get("validator_script_path", "")
            ),
            "validation_report_path": _normalize_text(
                (
                    stage_runtime_config.get("artifact_schema", {})
                    if isinstance(stage_runtime_config.get("artifact_schema", {}), dict)
                    else {}
                ).get("validation_report_path", "")
            ),
            "requires_real_data": bool(
                (
                    stage_runtime_config.get("artifact_schema", {})
                    if isinstance(stage_runtime_config.get("artifact_schema", {}), dict)
                    else {}
                ).get("requires_real_data", False)
            ),
            "next_stage": _normalize_text(
                (
                    stage_runtime_config.get("transition_contract", {})
                    if isinstance(stage_runtime_config.get("transition_contract", {}), dict)
                    else {}
                ).get("next_stage", "")
            ),
            "required_exit_phase_sequence": list(
                (
                    stage_runtime_config.get("transition_contract", {})
                    if isinstance(stage_runtime_config.get("transition_contract", {}), dict)
                    else {}
                ).get("required_exit_phase_sequence", [])
            ),
        }
        compact_stage_context = {
            "schema_version": "codex_stage_context_executor_v1",
            "run_id": _normalize_text(normalized_stage_context.get("run_id", "")),
            "experiment_id": _normalize_text(
                normalized_stage_context.get("experiment_id", "")
            ),
            "current_stage": current_stage,
            "artifact_scope_id": _normalize_text(
                normalized_stage_context.get("artifact_scope_id", "")
            ),
            "domain": domain,
            "user_goal": _truncate_text(
                normalized_stage_context.get("user_goal", ""),
                limit=400,
            ),
            "hypothesis_excerpt": _truncate_text(
                normalized_stage_context.get("hypothesis", ""),
                limit=1200,
            ),
            "objective_summary": _truncate_text(
                (
                    normalized_stage_context.get("objective_context", {})
                    if isinstance(normalized_stage_context.get("objective_context", {}), dict)
                    else {}
                ).get("summary", ""),
                limit=600,
            ),
            "requested_sandbox": _normalize_text(
                normalized_stage_context.get("requested_sandbox", "")
            ),
            "resolved_sandbox": _normalize_text(
                normalized_stage_context.get("resolved_sandbox", "")
            ),
            "sandbox_resolution_reason": _normalize_text(
                normalized_stage_context.get("sandbox_resolution_reason", "")
            ),
            "gpu_mode": _normalize_text(normalized_stage_context.get("gpu_mode", "")),
            "dataset_policy": _normalize_text(
                normalized_input_package.get("dataset_policy", "")
            ),
            "source_of_truth_order": _normalize_text_list(
                validation_design_review.get("source_of_truth_order", []),
                limit=8,
            ),
            "validation_design_review_summary": summarize_validation_design_review(
                validation_design_review
            ),
            "runtime_fingerprint_contract": (
                deepcopy(runtime_fingerprint_contract)
                if isinstance(runtime_fingerprint_contract, dict)
                else {}
            ),
            "restricted_dataset_network_allowed": bool(
                dataset_access_policy.get("restricted_dataset_network_allowed", False)
            ),
            "restricted_model_network_allowed": bool(
                dataset_access_policy.get("restricted_model_network_allowed", False)
            ),
            "public_pretrained_backbone_cache_root": _normalize_text(
                dataset_access_policy.get("public_pretrained_backbone_cache_root", "")
            ),
            "allowed_public_pretrained_backbone_model_ids": _normalize_text_list(
                dataset_access_policy.get(
                    "allowed_public_pretrained_backbone_model_ids",
                    [],
                ),
                limit=8,
            ),
            "dataset_access_policy": dataset_access_policy,
            "persistent_write_roots": (
                normalized_stage_context.get("persistent_write_roots", {})
                if isinstance(normalized_stage_context.get("persistent_write_roots", {}), dict)
                else {}
            ),
            "stage_runtime_overview": compact_stage_runtime,
        }
        compact_input_package = {
            "schema_version": _normalize_text(
                normalized_input_package.get("schema_version", "")
            ),
            "current_stage": _normalize_text(
                normalized_input_package.get("current_stage", current_stage)
            ),
            "artifact_scope_id": _normalize_text(
                normalized_input_package.get("artifact_scope_id", "")
            ),
            "dataset_policy": _normalize_text(
                normalized_input_package.get("dataset_policy", "")
            ),
            "gpu_mode": _normalize_text(normalized_input_package.get("gpu_mode", "")),
            "paper_entry_policy": _normalize_text(
                normalized_input_package.get("paper_entry_policy", "")
            ),
            "expected_artifacts": list(
                normalized_input_package.get("expected_artifacts", [])
                if isinstance(normalized_input_package.get("expected_artifacts", []), list)
                else []
            ),
            "requirements": _normalize_text_list(
                normalized_input_package.get("requirements", []),
                limit=8,
            ),
            "constraints": _normalize_text_list(
                normalized_input_package.get("constraints", []),
                limit=8,
            ),
        }
        compact_stage_handoff = {
            "prior_stage_summary": {
                "current_stage": _normalize_text(
                    normalized_prior_stage_summary.get("current_stage", "")
                ),
                "accepted_hypothesis": _truncate_text(
                    normalized_prior_stage_summary.get("accepted_hypothesis", ""),
                    limit=800,
                ),
                "current_stage_generated_dir": _normalize_text(
                    normalized_prior_stage_summary.get("current_stage_generated_dir", "")
                ),
                "carryover_manifest": (
                    normalized_prior_stage_summary.get("carryover_manifest", {})
                    if isinstance(normalized_prior_stage_summary.get("carryover_manifest", {}), dict)
                    else {}
                ),
            },
            "carried_generated_dirs": _normalize_text_list(
                normalized_stage_context.get("follow_up_context", {}).get(
                    "carried_generated_dirs",
                    [],
                )
                if isinstance(normalized_stage_context.get("follow_up_context", {}), dict)
                else [],
                limit=8,
            ),
        }
        benchmark_summary = {
            "protocol": (
                normalized_benchmark_evidence.get("protocol", {})
                if isinstance(normalized_benchmark_evidence.get("protocol", {}), dict)
                else {}
            ),
            "selected_target": (
                normalized_benchmark_evidence.get("selected_target", {})
                if isinstance(normalized_benchmark_evidence.get("selected_target", {}), dict)
                else {}
            ),
            "resolution_status": _normalize_text(
                normalized_benchmark_evidence.get("resolution_status", "")
            ),
        }
        executor_brief = {
            "schema_version": "codex_executor_brief_v1",
            "critical_constraints": stage1_critical_constraints,
            "current_stage": current_stage,
            "domain": domain,
            "objective_summary": compact_stage_context["objective_summary"],
            "hypothesis_excerpt": compact_stage_context["hypothesis_excerpt"],
            "requires_real_data": bool(compact_stage_runtime.get("requires_real_data", False)),
            "required_artifact_keys": compact_stage_runtime["required_artifact_keys"],
            "stage_artifact_dir": compact_stage_runtime["stage_artifact_dir"],
            "stage_generated_dir": compact_stage_runtime["stage_generated_dir"],
            "validator_script_path": compact_stage_runtime["validator_script_path"],
            "validation_report_path": compact_stage_runtime["validation_report_path"],
            "dataset_policy": compact_stage_context["dataset_policy"],
            "restricted_dataset_network_allowed": compact_stage_context["restricted_dataset_network_allowed"],
            "restricted_model_network_allowed": compact_stage_context["restricted_model_network_allowed"],
            "public_pretrained_backbone_cache_root": compact_stage_context[
                "public_pretrained_backbone_cache_root"
            ],
            "allowed_public_pretrained_backbone_model_ids": compact_stage_context[
                "allowed_public_pretrained_backbone_model_ids"
            ],
            "stage1_execution_budget": stage1_execution_budget,
            "stage1_dataset_slice_plan": stage1_dataset_slice_plan,
            "benchmark_summary": benchmark_summary,
            "follow_up_plan": self._extract_follow_up_plan(
                normalized_stage_context=normalized_stage_context,
                normalized_input_package=normalized_input_package,
            ),
            "validation_design_review_summary": summarize_validation_design_review(
                validation_design_review
            ),
            "runtime_fingerprint_contract": (
                deepcopy(runtime_fingerprint_contract)
                if isinstance(runtime_fingerprint_contract, dict)
                else {}
            ),
        }
        return {
            "stage_context": compact_stage_context,
            "stage_runtime_config": compact_stage_runtime,
            "validation_design_review": deepcopy(validation_design_review)
            if isinstance(validation_design_review, dict)
            else {},
            "runtime_fingerprint_contract": (
                deepcopy(runtime_fingerprint_contract)
                if isinstance(runtime_fingerprint_contract, dict)
                else {}
            ),
            "input_package": compact_input_package,
            "dataset_policy": {
                "dataset_policy": compact_stage_context["dataset_policy"],
                "gpu_mode": compact_input_package["gpu_mode"],
                "paper_entry_policy": compact_input_package["paper_entry_policy"],
                "requires_real_data": compact_stage_runtime["requires_real_data"],
            },
            "dataset_access_policy": dataset_access_policy,
            "stage_handoff": compact_stage_handoff,
            "prior_stage_summary": {
                "current_stage": compact_stage_handoff["prior_stage_summary"]["current_stage"],
                "accepted_hypothesis": compact_stage_handoff["prior_stage_summary"]["accepted_hypothesis"],
            },
            "benchmark_evidence": benchmark_summary,
            "dataset_registry_snapshot": (
                normalized_stage_context.get("dataset_registry", {})
                if isinstance(normalized_stage_context.get("dataset_registry", {}), dict)
                else {}
            ),
            "stage1_dataset_slice_plan": stage1_dataset_slice_plan,
            "executor_brief": executor_brief,
        }

    @staticmethod
    def _extract_follow_up_plan(
        *,
        normalized_stage_context: dict[str, Any],
        normalized_input_package: dict[str, Any],
    ) -> dict[str, Any]:
        resume_context = (
            normalized_stage_context.get("resume_context", {})
            if isinstance(normalized_stage_context.get("resume_context", {}), dict)
            else {}
        )
        if isinstance(resume_context.get("follow_up_context", {}), dict):
            return dict(resume_context.get("follow_up_context", {}))
        input_resume_context = (
            normalized_input_package.get("resume_context", {})
            if isinstance(normalized_input_package.get("resume_context", {}), dict)
            else {}
        )
        if isinstance(input_resume_context.get("follow_up_context", {}), dict):
            return dict(input_resume_context.get("follow_up_context", {}))
        compact = {
            "requested_stage": _normalize_text(resume_context.get("requested_stage", "")),
            "follow_up_intent": _normalize_text(
                input_resume_context.get("follow_up_intent", "")
                or resume_context.get("follow_up_intent", "")
            ),
            "recommended_next_action": _normalize_text(
                input_resume_context.get("recommended_next_action", "")
                or resume_context.get("recommended_next_action", "")
            ),
            "state_aware_route": _normalize_text(
                input_resume_context.get("state_aware_route", "")
                or resume_context.get("state_aware_route", "")
            ),
        }
        return {
            key: value
            for key, value in compact.items()
            if value not in ("", [], {})
        }
