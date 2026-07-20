from __future__ import annotations

import hashlib
import json
import shlex
from copy import deepcopy
from typing import Any

from core.experiment_artifact_contracts import build_stage_runtime_fingerprint_path
from core.experiment_stage_contracts import get_stage_contract, resolve_stage_name


VALIDATION_DESIGN_REVIEW_SCHEMA_VERSION = "validation_design_review_v1"
RUNTIME_FINGERPRINT_SCHEMA_VERSION = "stage_runtime_fingerprint_v1"

VALIDATION_SOURCE_OF_TRUTH_ORDER = [
    "runtime_fingerprint.host_observed",
    "implementation_review.review_facets",
    "host_claimability_tier/promotion_status/recommended_usage",
    "executor_reported_fields",
    "free_form_report_text",
]

CRITICAL_RUNTIME_FIELDS = [
    "dataset_hash",
    "entrypoint",
    "command_line",
    "config_hash",
]

RUNTIME_VERIFICATION_STATUSES = [
    "verified",
    "partially_verified",
    "unverified",
    "conflicted",
]

_STAGE_RUNTIME_EVIDENCE_REQUIRED = {
    "stage1_basic_validation": [
        "entrypoint",
        "command_line",
        "dataset_hash",
        "config_hash",
    ],
    "stage2_real_dataset_validation": list(CRITICAL_RUNTIME_FIELDS),
    "stage3_systematic_tuning": list(CRITICAL_RUNTIME_FIELDS),
    "stage4_research_exploration": list(CRITICAL_RUNTIME_FIELDS),
    "stage5_component_ablation": list(CRITICAL_RUNTIME_FIELDS),
    "completed": list(CRITICAL_RUNTIME_FIELDS),
}

_RESOURCE_DEGRADATION_ALLOWED_DEGRADATIONS = [
    "reduce_batch_size",
    "reduce_dataset_size",
    "reduce_epochs_or_steps",
    "freeze_noncritical_modules",
    "mixed_precision_if_supported",
    "gradient_accumulation_if_supported",
    "cpu_fallback_if_supported",
    "avoid_noncritical_large_checkpoint_download",
]

_RESOURCE_DEGRADATION_METHOD_CONTRACT_INVARIANTS = [
    "required_components",
    "required_intervention_points",
    "required_execution_path",
    "forbidden_substitutions",
    "forbidden_shortcuts",
]

_RESOURCE_PREFLIGHT_TRIGGER_CONDITIONS = [
    "oom",
    "checkpoint_too_large",
    "dependency_footprint_exceeds_budget",
    "storage_budget_exceeded",
]

_RUNTIME_FINGERPRINT_EXECUTOR_REPORTED_OPTIONAL_FIELDS = [
    "entrypoint",
    "command_line",
    "model_class",
    "checkpoint_id",
    "resource_degradations_used",
    "resource_degradation_notes",
]

_RESOURCE_METHOD_CRITICAL_NOTE_MARKERS = (
    "method-critical change",
    "method critical change",
    "changed required component",
    "removed required component",
    "replaced required component",
    "required_intervention_points",
    "removed required intervention point",
    "bypassed required execution path",
    "skipped required checkpoint",
    "forbidden substitution",
    "proxy fallback",
    "method substitution",
)


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _truncate_text(value: Any, *, limit: int = 400) -> str:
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


def _normalize_scalar_or_text_list(
    value: Any,
    *,
    limit: int | None = None,
) -> list[str]:
    if isinstance(value, list):
        return _normalize_text_list(value, limit=limit)
    text = _normalize_text(value)
    if not text:
        return []
    return [text][:limit] if limit is not None else [text]


def _normalize_bool(value: Any, *, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    normalized = _normalize_text(value).lower()
    if normalized in {"true", "1", "yes", "y", "on"}:
        return True
    if normalized in {"false", "0", "no", "n", "off"}:
        return False
    return bool(default)


def _normalize_budget_value(value: Any, *, default: str = "unknown") -> Any:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    normalized = _normalize_text(value)
    return normalized or default


def _command_mentions_entrypoint(command_text: Any, entrypoint_text: Any) -> bool:
    command = _normalize_text(command_text)
    entrypoint = _normalize_text(entrypoint_text)
    if not command or not entrypoint:
        return False
    if entrypoint in command:
        return True
    entrypoint_name = entrypoint.rsplit("/", 1)[-1]
    return bool(entrypoint_name and entrypoint_name in command)


def _split_command_tokens(command_text: Any) -> list[str]:
    command = _normalize_text(command_text)
    if not command:
        return []
    try:
        return [str(token).strip() for token in shlex.split(command) if str(token).strip()]
    except ValueError:
        return [token for token in command.split() if token]


def _is_python_launcher(token: Any) -> bool:
    normalized = _normalize_text(token).lower()
    if not normalized:
        return False
    launcher_name = normalized.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    return launcher_name == "py" or launcher_name.startswith("python")


def _is_python_compile_command(command_text: Any) -> bool:
    tokens = [token.lower() for token in _split_command_tokens(command_text)]
    if not tokens:
        return False
    if any(module_name in {"py_compile", "compileall"} for module_name in tokens):
        return True
    return False


def _parse_python_script_invocation(
    command_text: Any,
) -> tuple[str, tuple[str, ...]] | None:
    tokens = _split_command_tokens(command_text)
    if not tokens:
        return None
    if _is_python_launcher(tokens[0]):
        token_index = 1
        while token_index < len(tokens):
            token = tokens[token_index]
            if token in {"-m", "-c"}:
                return None
            if token.startswith("-"):
                token_index += 1
                continue
            return token, tuple(tokens[token_index + 1 :])
        return None
    if tokens[0].endswith(".py"):
        return tokens[0], tuple(tokens[1:])
    return None


def _command_lines_equivalent(
    left_command_text: Any,
    right_command_text: Any,
) -> bool:
    left_command = _normalize_text(left_command_text)
    right_command = _normalize_text(right_command_text)
    if not left_command or not right_command:
        return False
    if left_command == right_command:
        return True
    left_invocation = _parse_python_script_invocation(left_command)
    right_invocation = _parse_python_script_invocation(right_command)
    return bool(left_invocation and right_invocation and left_invocation == right_invocation)


def _select_host_observed_command_line(
    *,
    commands_run: Any,
    code_entrypoints: Any,
    executor_reported: dict[str, Any] | None = None,
) -> str:
    command_candidates = _normalize_text_list(commands_run, limit=32)
    entrypoint_candidates = _normalize_text_list(code_entrypoints, limit=8)
    normalized_executor_reported = (
        executor_reported if isinstance(executor_reported, dict) else {}
    )
    executor_entrypoint = _normalize_text(
        normalized_executor_reported.get("entrypoint", "")
    )
    if executor_entrypoint and executor_entrypoint not in entrypoint_candidates:
        entrypoint_candidates.append(executor_entrypoint)

    matching_commands: list[str] = []
    for entrypoint in entrypoint_candidates:
        for command in command_candidates:
            if (
                _command_mentions_entrypoint(command, entrypoint)
                and command not in matching_commands
            ):
                matching_commands.append(command)

    executor_command_line = _normalize_text(
        normalized_executor_reported.get("command_line", "")
    )
    if executor_command_line:
        for command in matching_commands:
            if _command_lines_equivalent(command, executor_command_line):
                return command

    for command in matching_commands:
        if not _is_python_compile_command(command):
            return command

    if matching_commands:
        return matching_commands[0]

    if executor_command_line:
        for command in command_candidates:
            if _command_lines_equivalent(command, executor_command_line):
                return command

    if len(command_candidates) == 1 and "python" in command_candidates[0].lower():
        return command_candidates[0]
    return ""


def _sha1_payload(payload: Any) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha1(encoded).hexdigest()


def _runtime_evidence_required_for_stage(stage: Any) -> list[str]:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    required = _STAGE_RUNTIME_EVIDENCE_REQUIRED.get(
        normalized_stage,
        CRITICAL_RUNTIME_FIELDS,
    )
    return _normalize_text_list(required)


def _build_resource_degradation_policy() -> dict[str, Any]:
    return {
        "allowed_on_scientific_path_if_method_contract_preserved": True,
        "allowed_degradations": list(_RESOURCE_DEGRADATION_ALLOWED_DEGRADATIONS),
        "method_contract_invariants": list(
            _RESOURCE_DEGRADATION_METHOD_CONTRACT_INVARIANTS
        ),
        "degradation_becomes_preflight_if_method_critical_changed": True,
        "noncritical_module_rule": (
            "Only modules absent from required_components and "
            "required_intervention_points may be frozen."
        ),
        "noncritical_checkpoint_rule": (
            "Only checkpoints absent from required_execution_path may be "
            "skipped or avoided."
        ),
        "claimability_if_method_critical_change_detected": "none",
    }


def _build_compute_budget(
    *,
    objective_context: dict[str, Any],
    input_package: dict[str, Any],
) -> dict[str, Any]:
    resource_constraints = (
        objective_context.get("resource_constraints", {})
        if isinstance(objective_context.get("resource_constraints", {}), dict)
        else {}
    )
    local_hardware = (
        resource_constraints.get("local_hardware", {})
        if isinstance(resource_constraints.get("local_hardware", {}), dict)
        else {}
    )
    gpu_mode = (
        _normalize_text(local_hardware.get("gpu_mode", ""))
        or _normalize_text(resource_constraints.get("gpu_mode", ""))
        or _normalize_text(input_package.get("gpu_mode", ""))
        or "unknown"
    )
    return {
        "local_hardware": {
            "gpu_memory_gb": _normalize_budget_value(
                local_hardware.get(
                    "gpu_memory_gb",
                    resource_constraints.get("gpu_memory_gb", ""),
                )
            ),
            "storage_budget_gb": _normalize_budget_value(
                local_hardware.get(
                    "storage_budget_gb",
                    resource_constraints.get("storage_budget_gb", ""),
                )
            ),
            "dependency_budget_gb": _normalize_budget_value(
                local_hardware.get(
                    "dependency_budget_gb",
                    resource_constraints.get("dependency_budget_gb", ""),
                )
            ),
            "gpu_mode": gpu_mode,
            "allow_cpu_fallback": _normalize_bool(
                local_hardware.get(
                    "allow_cpu_fallback",
                    resource_constraints.get("allow_cpu_fallback", True),
                ),
                default=True,
            ),
        },
        "preflight_trigger_conditions": list(_RESOURCE_PREFLIGHT_TRIGGER_CONDITIONS),
        "budget_exceeded_triggers_require_known_budget": True,
        "unknown_budget_fields_soft_warning_only": True,
        "resource_budget_notes": _normalize_scalar_or_text_list(
            resource_constraints.get("notes", []),
            limit=8,
        ),
    }


def _build_engineering_preflight_policy(
    *,
    compute_budget: dict[str, Any],
) -> dict[str, Any]:
    return {
        "formal_stage0_added": False,
        "claimability_if_used": "none",
        "allowed_outputs": [
            "smoke run",
            "proxy run",
            "dependency bootstrap",
        ],
        "allowed_resource_triggers": list(
            compute_budget.get("preflight_trigger_conditions", [])
            if isinstance(compute_budget.get("preflight_trigger_conditions", []), list)
            else _RESOURCE_PREFLIGHT_TRIGGER_CONDITIONS
        ),
        "required_labeling": [
            "engineering_preflight",
            "non_claimable",
            "proxy_or_substitution_if_any",
        ],
        "expected_host_outcome": "diagnostic_only_or_rejected_for_claim",
        "successful_preflight_does_not_support_scientific_transition": True,
        "workflow_debug_success_is_not_scientific_success": True,
        "non_admissible_for_scientific_transition": True,
    }


def _resource_constraints_summary(compute_budget: dict[str, Any]) -> str:
    local_hardware = (
        compute_budget.get("local_hardware", {})
        if isinstance(compute_budget.get("local_hardware", {}), dict)
        else {}
    )
    return ", ".join(
        [
            f"gpu_memory_gb={local_hardware.get('gpu_memory_gb', 'unknown')}",
            f"storage_budget_gb={local_hardware.get('storage_budget_gb', 'unknown')}",
            f"dependency_budget_gb={local_hardware.get('dependency_budget_gb', 'unknown')}",
            f"gpu_mode={local_hardware.get('gpu_mode', 'unknown')}",
            f"allow_cpu_fallback={bool(local_hardware.get('allow_cpu_fallback', False))}",
        ]
    )


def build_validation_design_contract(
    stage: Any,
    *,
    artifact_scope_id: str = "",
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    return {
        "schema_version": "validation_design_contract_v1",
        "stage": normalized_stage,
        "artifact_scope_id": _normalize_text(artifact_scope_id),
        "host_owned": True,
        "formal_stage0_added": False,
        "first_round_scope": ["Phase A", "Phase B"],
        "deferred_scope": ["Phase C"],
        "required_sections": [
            "claim_decomposition",
            "method_contract",
            "evaluation_charter",
            "risk_register",
            "paper_evidence_budget",
            "claimability_rules",
            "targeted_optimization_plan",
            "engineering_preflight_policy",
        ],
        "source_of_truth_order": list(VALIDATION_SOURCE_OF_TRUTH_ORDER),
    }


def build_runtime_fingerprint_contract(
    stage: Any,
    *,
    artifact_scope_id: str = "",
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(stage, "stage1_basic_validation")
    return {
        "schema_version": "runtime_fingerprint_contract_v1",
        "stage": normalized_stage,
        "artifact_scope_id": _normalize_text(artifact_scope_id),
        "runtime_fingerprint_path": build_stage_runtime_fingerprint_path(
            normalized_stage,
            artifact_scope_id=artifact_scope_id,
        ),
        "source_of_truth_field": "host_observed",
        "critical_runtime_fields": list(CRITICAL_RUNTIME_FIELDS),
        "verification_status_values": list(RUNTIME_VERIFICATION_STATUSES),
        "executor_reported_optional_fields": list(
            _RUNTIME_FINGERPRINT_EXECUTOR_REPORTED_OPTIONAL_FIELDS
        ),
        "host_normalization_required": True,
    }


def build_validation_design_review(
    *,
    current_stage: Any,
    hypothesis: Any,
    domain: Any,
    user_goal: Any,
    objective_context: dict[str, Any] | None = None,
    stage_runtime_config: dict[str, Any] | None = None,
    input_package: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(current_stage, "stage1_basic_validation")
    normalized_objective_context = (
        objective_context if isinstance(objective_context, dict) else {}
    )
    normalized_stage_runtime_config = (
        stage_runtime_config if isinstance(stage_runtime_config, dict) else {}
    )
    normalized_input_package = input_package if isinstance(input_package, dict) else {}
    stage_contract = get_stage_contract(normalized_stage)
    artifact_schema = (
        normalized_stage_runtime_config.get("artifact_schema", {})
        if isinstance(normalized_stage_runtime_config.get("artifact_schema", {}), dict)
        else {}
    )
    stage_goal = _normalize_text(stage_contract.get("goal", ""))
    objective_summary = _normalize_text(normalized_objective_context.get("summary", ""))
    requirements = _normalize_text_list(normalized_input_package.get("requirements", []), limit=6)
    constraints = _normalize_text_list(normalized_input_package.get("constraints", []), limit=6)
    resource_degradation_policy = _build_resource_degradation_policy()
    compute_budget = _build_compute_budget(
        objective_context=normalized_objective_context,
        input_package=normalized_input_package,
    )
    engineering_preflight_policy = _build_engineering_preflight_policy(
        compute_budget=compute_budget
    )

    return {
        "schema_version": VALIDATION_DESIGN_REVIEW_SCHEMA_VERSION,
        "current_stage": normalized_stage,
        "domain": _normalize_text(domain),
        "user_goal": _normalize_text(user_goal),
        "hypothesis_excerpt": _truncate_text(hypothesis, limit=1200),
        "objective_summary": _truncate_text(objective_summary, limit=800),
        "source_of_truth_order": list(VALIDATION_SOURCE_OF_TRUTH_ORDER),
        "claim_decomposition": {
            "primary_claim": _truncate_text(hypothesis, limit=300),
            "secondary_claims": [],
            "mechanism_claim": "",
            "non_claims": [
                "Engineering preflight outputs are not scientific claim evidence.",
                "Free-form report language is not source-of-truth when host-derived validation fields disagree.",
            ],
        },
        "method_contract": {
            "required_components": [],
            "required_intervention_points": [],
            "required_data_modalities": [],
            "required_execution_path": [
                "stage-owned runnable entrypoint on real, traceable data"
            ],
            "allowed_substitutions": [],
            "forbidden_substitutions": [
                "proxy backbone on scientific path",
                "artifact-only narrative path",
            ],
            "forbidden_shortcuts": [
                "engineering-preflight-only success promoted as scientific evidence",
                "free-form report claims overriding host-observed runtime facts",
            ],
            "fallback_policy": {
                "allowed_for_preflight": True,
                "allowed_for_scientific_stage": False,
                "allowed_for_scientific_stage_clarification": (
                    "This field refers to proxy fallback, method substitution, "
                    "or convenience fallback. Resource degradation is not "
                    "treated as fallback when required_components, "
                    "required_intervention_points, required_execution_path, "
                    "and forbidden_substitutions remain preserved."
                ),
                "claimability_if_used": "none",
                "resource_degradation_policy": resource_degradation_policy,
            },
            "runtime_evidence_required": _runtime_evidence_required_for_stage(
                normalized_stage
            ),
            "behavioral_sanity_checks": [],
        },
        "evaluation_charter": {
            "stage_goal": stage_goal,
            "required_artifact_keys": list(
                artifact_schema.get("required_artifact_keys", [])
            )
            if isinstance(artifact_schema.get("required_artifact_keys", []), list)
            else [],
            "current_stage_required_evidence": _normalize_text_list(
                stage_contract.get("required_evidence", []),
                limit=8,
            ),
            "requirements_excerpt": requirements,
            "constraints_excerpt": constraints,
        },
        "risk_register": {
            "likely_confounders": [
                "method-faithfulness drift",
                "proxy backbone substitution",
                "report text overstating executable behavior",
            ],
            "fairness_threats": [],
            "shortcut_risks": [
                "stage success derived from preflight-only path",
                "baseline/comparison metadata missing during scientific promotion",
            ],
            "negative_controls": [],
        },
        "paper_evidence_budget": {
            "first_round_scope": ["Phase A", "Phase B"],
            "phase_c_deferred": True,
            "main_text_candidate_requires": [
                "host-observed runtime evidence",
                "host-final claimability assignment",
                "required comparison metadata when applicable",
            ],
        },
        "claimability_rules": {
            "precedence": [
                "none_if",
                "diagnostic_only_if",
                "appendix_only_if",
                "supporting_only_if",
                "main_text_candidate_requires",
            ],
            "default": "diagnostic_only",
            "missing_required_metadata": "diagnostic_only",
            "none_if": [
                "engineering_preflight_only",
                "forbidden_substitution_detected",
                "proxy_backbone_used_on_scientific_path",
            ],
            "diagnostic_only_if": [
                "critical_runtime_fields_unverified",
                "comparison_metadata_incomplete",
            ],
            "appendix_only_if": [],
            "supporting_only_if": [],
            "main_text_candidate_requires": [
                "host_observed_runtime_verified",
                "host_derived_review_facets_not_blocked",
            ],
        },
        "targeted_optimization_plan": {
            "preferred_datasets": [],
            "mandatory_baselines": [],
            "metric_priority": [],
            "compute_budget": compute_budget,
            "likely_failure_modes": [
                "proxy substitution under pressure to finish early",
                "scientific path missing stage-owned runtime evidence",
            ],
            "recovery_hints": [],
        },
        "engineering_preflight_policy": engineering_preflight_policy,
    }


def summarize_validation_design_review(payload: dict[str, Any] | None) -> dict[str, Any]:
    review = payload if isinstance(payload, dict) else {}
    method_contract = (
        review.get("method_contract", {})
        if isinstance(review.get("method_contract", {}), dict)
        else {}
    )
    fallback_policy = (
        method_contract.get("fallback_policy", {})
        if isinstance(method_contract.get("fallback_policy", {}), dict)
        else {}
    )
    resource_degradation_policy = (
        fallback_policy.get("resource_degradation_policy", {})
        if isinstance(fallback_policy.get("resource_degradation_policy", {}), dict)
        else {}
    )
    claimability_rules = (
        review.get("claimability_rules", {})
        if isinstance(review.get("claimability_rules", {}), dict)
        else {}
    )
    targeted_optimization_plan = (
        review.get("targeted_optimization_plan", {})
        if isinstance(review.get("targeted_optimization_plan", {}), dict)
        else {}
    )
    compute_budget = (
        targeted_optimization_plan.get("compute_budget", {})
        if isinstance(targeted_optimization_plan.get("compute_budget", {}), dict)
        else {}
    )
    engineering_preflight_policy = (
        review.get("engineering_preflight_policy", {})
        if isinstance(review.get("engineering_preflight_policy", {}), dict)
        else {}
    )
    return {
        "schema_version": _normalize_text(review.get("schema_version", "")),
        "current_stage": _normalize_text(review.get("current_stage", "")),
        "objective_summary": _truncate_text(review.get("objective_summary", ""), limit=300),
        "primary_claim": _truncate_text(
            (
                review.get("claim_decomposition", {})
                if isinstance(review.get("claim_decomposition", {}), dict)
                else {}
            ).get("primary_claim", ""),
            limit=300,
        ),
        "forbidden_substitutions": _normalize_text_list(
            method_contract.get("forbidden_substitutions", []),
            limit=6,
        ),
        "forbidden_shortcuts": _normalize_text_list(
            method_contract.get("forbidden_shortcuts", []),
            limit=6,
        ),
        "critical_runtime_fields": _normalize_text_list(
            method_contract.get("runtime_evidence_required", []),
            limit=8,
        ),
        "claimability_precedence": _normalize_text_list(
            claimability_rules.get("precedence", []),
            limit=8,
        ),
        "resource_constraints_summary": _resource_constraints_summary(compute_budget),
        "resource_degradation_allowed_on_scientific_path_if_method_contract_preserved": bool(
            resource_degradation_policy.get(
                "allowed_on_scientific_path_if_method_contract_preserved",
                False,
            )
        ),
        "allowed_resource_degradations": _normalize_text_list(
            resource_degradation_policy.get("allowed_degradations", []),
            limit=16,
        ),
        "resource_degradation_invariants": _normalize_text_list(
            resource_degradation_policy.get("method_contract_invariants", []),
            limit=8,
        ),
        "preflight_trigger_conditions": _normalize_text_list(
            compute_budget.get("preflight_trigger_conditions", []),
            limit=8,
        ),
        "unknown_budget_fields_soft_warning_only": bool(
            compute_budget.get("unknown_budget_fields_soft_warning_only", False)
        ),
        "preflight_is_non_claimable": _normalize_text(
            engineering_preflight_policy.get("claimability_if_used", "")
        )
        == "none",
        "scientific_transition_requires_minimal_faithful_real_data": True,
    }


def build_runtime_fingerprint_scaffold(
    *,
    current_stage: Any,
    artifact_scope_id: Any = "",
    executor_reported: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(current_stage, "stage1_basic_validation")
    return {
        "schema_version": RUNTIME_FINGERPRINT_SCHEMA_VERSION,
        "stage_name": normalized_stage,
        "artifact_scope_id": _normalize_text(artifact_scope_id),
        "source_of_truth_order": list(VALIDATION_SOURCE_OF_TRUTH_ORDER),
        "critical_runtime_fields": list(CRITICAL_RUNTIME_FIELDS),
        "executor_reported": deepcopy(executor_reported) if isinstance(executor_reported, dict) else {},
        "host_observed": {},
        "verification_status": "unverified",
        "missing_critical_fields": list(CRITICAL_RUNTIME_FIELDS),
        "verification_notes": [
            "Host runtime normalization has not been completed yet."
        ],
        "retain_for_diagnostics": True,
    }


def normalize_runtime_fingerprint(
    *,
    current_stage: Any,
    artifact_scope_id: Any = "",
    candidate_payload: dict[str, Any] | None = None,
    executor_output_payload: dict[str, Any] | None = None,
    run_manifest_payload: dict[str, Any] | None = None,
    dataset_manifest_payload: dict[str, Any] | None = None,
    artifact_layout: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(current_stage, "stage1_basic_validation")
    candidate = candidate_payload if isinstance(candidate_payload, dict) else {}
    executor_output = executor_output_payload if isinstance(executor_output_payload, dict) else {}
    run_manifest = run_manifest_payload if isinstance(run_manifest_payload, dict) else {}
    dataset_manifest = dataset_manifest_payload if isinstance(dataset_manifest_payload, dict) else {}
    layout = artifact_layout if isinstance(artifact_layout, dict) else {}

    executor_reported = (
        deepcopy(candidate.get("executor_reported", {}))
        if isinstance(candidate.get("executor_reported", {}), dict)
        else (
            deepcopy(candidate)
            if candidate and "executor_reported" not in candidate
            else {}
        )
    )
    commands_run = (
        executor_output.get("commands_run", [])
        if isinstance(executor_output.get("commands_run", []), list)
        else []
    )
    code_entrypoints = (
        run_manifest.get("code_entrypoints", [])
        if isinstance(run_manifest.get("code_entrypoints", []), list)
        else []
    )
    data_source = (
        dataset_manifest.get("data_source", {})
        if isinstance(dataset_manifest.get("data_source", {}), dict)
        else {}
    )
    host_observed = {
        "entrypoint": _normalize_text(code_entrypoints[0] if code_entrypoints else ""),
        "command_line": _select_host_observed_command_line(
            commands_run=commands_run,
            code_entrypoints=code_entrypoints,
            executor_reported=executor_reported,
        ),
        "config_hash": _sha1_payload(
            {
                "stage_name": normalized_stage,
                "artifact_scope_id": _normalize_text(artifact_scope_id),
                "run_manifest": run_manifest,
            }
        ),
        "dataset_hash": _sha1_payload(data_source) if data_source else "",
        "output_artifact_paths": (
            deepcopy(layout.get("canonical_container_paths", {}))
            if isinstance(layout.get("canonical_container_paths", {}), dict)
            else {}
        ),
    }

    conflicts: list[str] = []
    for field_name in ("entrypoint", "command_line"):
        executor_value = _normalize_text(executor_reported.get(field_name, ""))
        host_value = _normalize_text(host_observed.get(field_name, ""))
        values_match = (
            _command_lines_equivalent(executor_value, host_value)
            if field_name == "command_line"
            else executor_value == host_value
        )
        if executor_value and host_value and not values_match:
            conflicts.append(field_name)

    missing_critical_fields = [
        field_name
        for field_name in CRITICAL_RUNTIME_FIELDS
        if not _normalize_text(host_observed.get(field_name, ""))
    ]
    if conflicts:
        verification_status = "conflicted"
    elif not missing_critical_fields:
        verification_status = "verified"
    elif len(missing_critical_fields) < len(CRITICAL_RUNTIME_FIELDS):
        verification_status = "partially_verified"
    else:
        verification_status = "unverified"

    verification_notes = []
    if conflicts:
        verification_notes.append(
            "Executor-reported runtime fields conflict with host-observed runtime fields: "
            + ", ".join(conflicts)
        )
    elif missing_critical_fields:
        verification_notes.append(
            "Host runtime normalization is incomplete for critical fields: "
            + ", ".join(missing_critical_fields)
        )
    else:
        verification_notes.append("Host runtime normalization completed for critical fields.")

    return {
        "schema_version": RUNTIME_FINGERPRINT_SCHEMA_VERSION,
        "stage_name": normalized_stage,
        "artifact_scope_id": _normalize_text(artifact_scope_id),
        "source_of_truth_order": list(VALIDATION_SOURCE_OF_TRUTH_ORDER),
        "critical_runtime_fields": list(CRITICAL_RUNTIME_FIELDS),
        "executor_reported": executor_reported,
        "host_observed": host_observed,
        "verification_status": verification_status,
        "missing_critical_fields": missing_critical_fields,
        "verification_notes": verification_notes,
        "retain_for_diagnostics": True,
    }


def build_review_facets(
    *,
    reviewer_output_payload: dict[str, Any] | None = None,
    runtime_fingerprint: dict[str, Any] | None = None,
    artifact_validation: dict[str, Any] | None = None,
    validation_design_review: dict[str, Any] | None = None,
) -> dict[str, Any]:
    reviewer_output = reviewer_output_payload if isinstance(reviewer_output_payload, dict) else {}
    fingerprint = runtime_fingerprint if isinstance(runtime_fingerprint, dict) else {}
    validation_summary = artifact_validation if isinstance(artifact_validation, dict) else {}
    design_review = validation_design_review if isinstance(validation_design_review, dict) else {}
    verdict = _normalize_text(reviewer_output.get("verdict", "")).lower()
    hypothesis_faithfulness = (
        reviewer_output.get("hypothesis_faithfulness", {})
        if isinstance(reviewer_output.get("hypothesis_faithfulness", {}), dict)
        else {}
    )
    stage_fit = (
        reviewer_output.get("stage_fit", {})
        if isinstance(reviewer_output.get("stage_fit", {}), dict)
        else {}
    )
    fingerprint_status = _normalize_text(
        fingerprint.get("verification_status", "unverified")
    )
    missing_critical_fields = _normalize_text_list(
        fingerprint.get("missing_critical_fields", []),
        limit=8,
    )
    method_contract = (
        design_review.get("method_contract", {})
        if isinstance(design_review.get("method_contract", {}), dict)
        else {}
    )
    forbidden_substitutions = _normalize_text_list(
        method_contract.get("forbidden_substitutions", []),
        limit=8,
    )
    fallback_policy = (
        method_contract.get("fallback_policy", {})
        if isinstance(method_contract.get("fallback_policy", {}), dict)
        else {}
    )
    resource_degradation_policy = (
        fallback_policy.get("resource_degradation_policy", {})
        if isinstance(fallback_policy.get("resource_degradation_policy", {}), dict)
        else {}
    )
    executor_reported = (
        fingerprint.get("executor_reported", {})
        if isinstance(fingerprint.get("executor_reported", {}), dict)
        else {}
    )
    executor_reported_degradations = _normalize_text_list(
        executor_reported.get("resource_degradations_used", []),
        limit=16,
    )
    executor_reported_degradation_notes = _normalize_scalar_or_text_list(
        executor_reported.get("resource_degradation_notes", []),
        limit=8,
    )
    allowed_resource_degradations = {
        item
        for item in _normalize_text_list(
            resource_degradation_policy.get("allowed_degradations", []),
            limit=32,
        )
    }
    required_runtime_fields = _normalize_text_list(
        method_contract.get("runtime_evidence_required", []),
        limit=8,
    ) or _normalize_text_list(
        fingerprint.get("critical_runtime_fields", []),
        limit=8,
    )
    required_runtime_field_set = set(required_runtime_fields)
    missing_required_runtime_fields = [
        field_name
        for field_name in missing_critical_fields
        if field_name in required_runtime_field_set
    ]
    review_summary = _normalize_text(reviewer_output.get("summary", ""))
    artifact_ready = bool(validation_summary.get("ready", False))
    validation_details = (
        validation_summary.get("details", {})
        if isinstance(validation_summary.get("details", {}), dict)
        else {}
    )
    dataset_manifest_detail = (
        validation_details.get("dataset_manifest_json", {})
        if isinstance(validation_details.get("dataset_manifest_json", {}), dict)
        else {}
    )
    dataset_is_real = bool(dataset_manifest_detail.get("is_real_data", False))

    runtime_conformance_status = "not_assessed"
    runtime_conformance_reason = "Host-observed runtime fingerprint has not been fully normalized yet."
    if fingerprint_status == "verified":
        runtime_conformance_status = "passed"
        runtime_conformance_reason = (
            "Host-observed runtime fingerprint verified the required runtime fields."
        )
    elif fingerprint_status == "partially_verified":
        if missing_required_runtime_fields:
            runtime_conformance_status = "blocked"
            runtime_conformance_reason = (
                "Host-observed runtime fingerprint is only partially verified and still "
                "misses required runtime fields: "
                + ", ".join(missing_required_runtime_fields)
            )
        else:
            runtime_conformance_status = "partially_verified"
            runtime_conformance_reason = (
                "Host-observed runtime fingerprint is partially verified, but all "
                "stage-required runtime fields are present."
            )
    elif fingerprint_status == "conflicted":
        runtime_conformance_status = "blocked"
        runtime_conformance_reason = (
            "Host-observed runtime fingerprint conflicts with executor-reported values."
        )
    elif fingerprint_status == "unverified" and (required_runtime_fields or fingerprint):
        runtime_conformance_status = "blocked"
        runtime_conformance_reason = (
            "Host-observed runtime fingerprint has not verified the required runtime fields."
        )

    def _facet(status: str, reason: str) -> dict[str, str]:
        return {
            "status": _normalize_text(status) or "not_assessed",
            "reason": _normalize_text(reason),
        }

    potential_method_contract_risk = "none"
    degradation_notes_blob = " ".join(executor_reported_degradation_notes).lower()
    if any(
        marker in degradation_notes_blob
        for marker in _RESOURCE_METHOD_CRITICAL_NOTE_MARKERS
    ):
        potential_method_contract_risk = "declared_method_critical_change"
    elif executor_reported_degradations and (
        not allowed_resource_degradations
        or any(
            item not in allowed_resource_degradations
            for item in executor_reported_degradations
        )
    ):
        potential_method_contract_risk = "possible"

    return {
        "method_contract_verdict": _facet(
            "passed" if verdict == "pass" else ("blocked" if verdict == "revise" else "not_assessed"),
            review_summary
            or "Host-derived method-contract facet mirrors the reviewer verdict in batch 1.",
        ),
        "static_conformance_verdict": _facet(
            _normalize_text(hypothesis_faithfulness.get("status", "")) or "not_assessed",
            _normalize_text(hypothesis_faithfulness.get("reason", ""))
            or "No explicit hypothesis-faithfulness signal was available.",
        ),
        "runtime_conformance_verdict": _facet(
            runtime_conformance_status,
            runtime_conformance_reason,
        ),
        "dataset_eligibility_verdict": _facet(
            "passed" if dataset_is_real else ("blocked" if artifact_ready else "not_assessed"),
            (
                "Artifact validation reports a real-data dataset manifest."
                if dataset_is_real
                else (
                    "Artifact validation did not confirm a real-data dataset manifest."
                    if artifact_ready
                    else "Dataset eligibility has not been fully assessed yet."
                )
            ),
        ),
        "comparison_fairness_verdict": _facet(
            "not_applicable",
            "Comparison fairness is not assessed in batch 1 host-derived review facets.",
        ),
        "evidence_admissibility_verdict": _facet(
            (
                "passed"
                if artifact_ready and runtime_conformance_status in {"passed", "partially_verified"}
                else "blocked"
            ),
            (
                "Artifacts are ready and the required runtime evidence is admissible."
                if artifact_ready and runtime_conformance_status in {"passed", "partially_verified"}
                else "Scientific evidence is not yet admissible because artifacts or required runtime evidence are incomplete."
            ),
        ),
        "forbidden_substitution_watchlist": forbidden_substitutions,
        "resource_degradation_review_note": {
            "executor_reported_degradations": executor_reported_degradations,
            "executor_reported_notes": executor_reported_degradation_notes,
            "potential_method_contract_risk": potential_method_contract_risk,
            "host_action": "diagnostic_note_only",
            "source_of_truth": "executor_reported_only",
        },
    }
