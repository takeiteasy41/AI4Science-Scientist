from __future__ import annotations

from typing import Any

from core.experiment_artifact_contracts import (
    build_canonical_artifact_paths,
    build_stage_artifact_dir,
    build_stage_generated_dir,
    try_extract_artifact_scope_id,
)
from core.experiment_control_contracts import resolve_targeted_stage_action
from core.host_transition_gate_text import (
    build_host_transition_route_reason_line,
    build_host_transition_route_reason_prefix,
)
from core.experiment_writer_contracts import render_stage_writer_contract
from core.project_reviewer_contract import build_project_reviewer_contract_for_llm

_TARGETED_ACTION_GUIDANCE = {
    "revise_hypothesis_faithful_implementation": {
        "artifact_requirement": (
            "Revise the executable implementation so the runnable code path, not just the saved artifacts, actually matches the current stage hypothesis and then refresh the structured evidence from that rerun."
        ),
        "anti_hallucination_guard": (
            "Do not treat a passing validator, green exit code, or edited run_manifest/report text as proof of hypothesis-faithful execution when the executable code path still behaves like a simple proxy or convenience script."
        ),
    },
    "document_hypothesis_faithful_validation": {
        "artifact_requirement": (
            "Write machine-readable stage evidence that shows the current run actually performed "
            "hypothesis-faithful validation with the executed dataset, concrete configuration, "
            "and observed metric outputs."
        ),
        "anti_hallucination_guard": (
            "Do not claim the hypothesis was validated, supported, or reproduced from intent, "
            "planned work, or narrative text alone. Cite concrete run outputs and persisted "
            "structured evidence."
        ),
    },
    "compare_against_stage2_baseline": {
        "artifact_requirement": (
            "Write a machine-readable baseline comparison artifact that records the Stage 2 "
            "baseline values, the current Stage 3 values, the shared dataset and metric basis, "
            "and the deltas used for comparison."
        ),
        "anti_hallucination_guard": (
            "Do not claim improvement, regression, or competitive performance without a side-by-side "
            "comparison on the same evaluation basis."
        ),
    },
    "repair_stage3_baseline_comparison_shape": {
        "artifact_requirement": (
            "Repair Stage 3 baseline_comparison so the structured artifact exposes the validator-facing "
            "provenance fields for both compared numbers on a shared evaluation basis."
        ),
        "anti_hallucination_guard": (
            "Do not treat nested baseline/tuned_result narrative objects as sufficient when the validator "
            "still requires explicit origin and run-reference fields."
        ),
    },
    "finalize_stage3_validation_capture": {
        "artifact_requirement": (
            "Finalize the top-level Stage 3 validation capture by running the checked-in validator, "
            "persisting its report, and mirroring validator_script, validation_report_path, validator_status, "
            "and validator_exit_code under run_manifest.validation."
        ),
        "anti_hallucination_guard": (
            "Do not mark validator_status='passed' or validator_exit_code=0 from intent, partial edits, "
            "or stage_evidence.validation_capture alone; use the real validator result."
        ),
    },
    "finalize_stage4_validation_capture": {
        "artifact_requirement": (
            "Finalize the top-level Stage 4 validation capture by running the checked-in validator, "
            "persisting its report, and mirroring validator_script, validation_report_path, validator_status, "
            "and validator_exit_code under run_manifest.validation."
        ),
        "anti_hallucination_guard": (
            "Do not mark validator_status='passed' or validator_exit_code=0 from intent, partial edits, "
            "or stage_evidence.validation_capture alone; use the real validator result."
        ),
    },
    "finalize_stage5_validation_capture": {
        "artifact_requirement": (
            "Finalize the top-level Stage 5 validation capture by running the checked-in validator, "
            "persisting its report, and mirroring validator_script, validation_report_path, validator_status, "
            "and validator_exit_code under run_manifest.validation."
        ),
        "anti_hallucination_guard": (
            "Do not mark validator_status='passed' or validator_exit_code=0 from intent, partial edits, "
            "or stage_evidence.validation_capture alone; use the real validator result."
        ),
    },
    "document_novelty_note": {
        "artifact_requirement": (
            "Write a machine-readable novelty note that ties the claimed research difference to "
            "specific implementation or evaluation evidence from this run."
        ),
        "anti_hallucination_guard": (
            "Do not claim novelty, contribution, or publishable insight from intention, refactoring, "
            "or unmeasured behavior alone."
        ),
    },
    "record_controlled_fairness_check": {
        "artifact_requirement": (
            "Write a machine-readable controlled fairness or ablation artifact that isolates the "
            "changed factor, records the control condition, and reports the compared outcomes."
        ),
        "anti_hallucination_guard": (
            "Do not claim causality, component contribution, or fairness conclusions without a "
            "controlled before-and-after comparison."
        ),
    },
}


def _build_host_transition_judgment_lines(
    *,
    current_stage: str,
    state_evidence: dict[str, Any] | None,
) -> list[str]:
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    host_transition_gate = (
        normalized_state_evidence.get("host_transition_gate", {})
        if isinstance(normalized_state_evidence.get("host_transition_gate", {}), dict)
        else {}
    )
    route_reason = str(host_transition_gate.get("route_reason", "") or "").strip()
    line = build_host_transition_route_reason_line(
        current_stage=current_stage,
        route_reason=route_reason,
    )
    return [line] if line else []


def _should_force_stage1_manifest_contract(
    *,
    current_stage: str,
    missing_artifacts: list[str],
    invalid_artifacts: list[str],
    follow_up_context: dict[str, Any],
) -> bool:
    if str(current_stage or "").strip() != "stage1_basic_validation":
        return False
    if any(
        field in {"dataset_manifest_json", "run_manifest_json"}
        for field in [*missing_artifacts, *invalid_artifacts]
    ):
        return True
    return (
        str(follow_up_context.get("state_aware_route", "") or "").strip()
        == "stage_contract_incomplete"
    )


def _build_stage1_manifest_contract_lines() -> list[str]:
    writer_contract = render_stage_writer_contract(
        "stage1_basic_validation",
        mode="repair",
        compact=True,
    )
    writer_contract = writer_contract.replace(
        (
            "- note: Keep mirrored_to_root=true and write canonical_artifact_paths "
            "in dataset_manifest.json as well as run_manifest.json."
        ),
        (
            "- note: mirrored_to_root=true; write canonical_artifact_paths "
            "in dataset_manifest.json and run_manifest.json."
        ),
    )
    writer_contract = writer_contract.replace(
        "- note: Keep dataset_id, url, version, or citation directly on data_source.",
        "- note: Keep dataset_id/url/version/citation directly on data_source.",
    )
    writer_contract = writer_contract.replace(
        (
            "- note: Metrics must expose at least one numeric value at top level "
            "or under a top-level metrics object."
        ),
        "- note: Metrics must expose at least one numeric value at top level or under metrics.",
    )
    return [
        "Stage 1 priority override: repair manifest schema and entrypoint evidence.",
        writer_contract,
        "Terminal-action guard: one shell command string per terminal action.",
    ]


def _build_existing_file_update_guard_lines(current_stage: str) -> list[str]:
    normalized_stage = str(current_stage or "").strip()
    if not normalized_stage:
        return []
    return [
        (
            "File-update guard: update existing stage-owned files in place under "
            "the current experiment-scoped stage artifact and generated directories "
            "(especially dataset_manifest.json, run_manifest.json, report.md, and the runnable entrypoint); "
            "do not use create-only writes on existing paths."
        ),
    ]


def _should_force_stage2_run_manifest_contract(
    *,
    current_stage: str,
    target_action: str,
    missing_fields: list[str],
    missing_artifacts: list[str],
    invalid_artifacts: list[str],
    follow_up_context: dict[str, Any],
) -> bool:
    if str(current_stage or "").strip() != "stage2_real_dataset_validation":
        return False
    if target_action == "document_hypothesis_faithful_validation":
        return True
    if any(
        field in {"stage2_artifact_validation", "hypothesis_faithful_validation"}
        for field in missing_fields
    ):
        return True
    if any(
        artifact in {"run_manifest_json", "report_md"}
        for artifact in missing_artifacts
    ):
        return True
    if any(
        artifact in {"dataset_manifest_json", "run_manifest_json"}
        for artifact in invalid_artifacts
    ):
        return True
    return (
        str(follow_up_context.get("state_aware_route", "") or "").strip()
        == "stage_contract_incomplete"
    )


def _build_stage2_run_manifest_contract_lines(
    *,
    missing_fields: list[str],
    missing_artifacts: list[str] | None = None,
    invalid_artifacts: list[str] | None = None,
    artifact_scope_id: str = "",
) -> list[str]:
    focus_fields = [
        str(item).strip()
        for item in missing_fields
        if str(item).strip()
    ] or [
        "stage2_artifact_validation",
        "hypothesis_faithful_validation",
    ]
    if "validator_status" not in focus_fields:
        focus_fields.append("validator_status")
    missing_text = ", ".join(
        field for field in focus_fields if field != "validator_status"
    ) or "unknown"
    priority_artifacts = [
        artifact
        for artifact in _normalize_text_list(
            [*(missing_artifacts or []), *(invalid_artifacts or [])]
        )
        if artifact in {"dataset_manifest_json", "run_manifest_json", "report_md"}
    ]
    ordered_priority_artifacts = [
        artifact_name
        for artifact_name in (
            "dataset_manifest_json",
            "run_manifest_json",
            "report_md",
        )
        if artifact_name in set(priority_artifacts)
    ]
    priority_artifact_text = ", ".join(
        ordered_priority_artifacts
    ) or "run_manifest_json, report_md"
    stage2_run_manifest_path = (
        f"{build_stage_artifact_dir('stage2_real_dataset_validation', artifact_scope_id=artifact_scope_id)}"
        "/run_manifest.json"
    )
    stage2_generated_dir = build_stage_generated_dir(
        "stage2_real_dataset_validation",
        artifact_scope_id=artifact_scope_id,
    )
    canonical_paths = build_canonical_artifact_paths(
        include_optional=False,
        artifact_scope_id=artifact_scope_id,
    )
    return [
        "Stage 2 priority override: repair run_manifest/root before transition or paper-gate.",
        f"Priority fields: {missing_text}.",
        f"Priority files: {priority_artifact_text}.",
        render_stage_writer_contract(
            "stage2_real_dataset_validation",
            mode="repair",
            focus_fields=focus_fields,
            compact=True,
            artifact_scope_id=artifact_scope_id,
        ),
        (
            "Patch a Stage 2 entrypoint or writer under "
            f"`{stage2_generated_dir}/`; rerun rewrites `{stage2_run_manifest_path}`."
        ),
        (
            "Populate `stage_evidence.stage2_artifact_validation` and "
            "`stage_evidence.hypothesis_faithful_validation` from rerun."
        ),
        (
            "Fix invalid Stage 2 emitters before rerun; avoid JSON-only patches."
        ),
        "Set `code_entrypoints` to the Stage 2 generated path.",
        (
            "After repair rerun validator, mirror Stage 2 dataset_manifest.json, "
            "run_manifest.json, and report.md to the experiment-scoped canonical root, "
            f"refresh the experiment-scoped canonical run_manifest `{canonical_paths['run_manifest_json']}`, "
            "and stay until the validator-backed contract passes."
        ),
    ]


def _should_force_stage5_run_manifest_contract(
    *,
    current_stage: str,
    target_action: str,
    missing_fields: list[str],
    invalid_artifacts: list[str],
    follow_up_context: dict[str, Any],
) -> bool:
    if str(current_stage or "").strip() != "stage5_component_ablation":
        return False
    if target_action == "record_controlled_fairness_check":
        return True
    if any(
        field in {"ablation_table", "component_comparison", "controlled_fairness_check"}
        for field in missing_fields
    ):
        return True
    if "run_manifest_json" in invalid_artifacts:
        return True
    return (
        str(follow_up_context.get("state_aware_route", "") or "").strip()
        == "stage_contract_incomplete"
    )


def _build_stage5_run_manifest_contract_lines(
    *,
    missing_fields: list[str],
) -> list[str]:
    focus_fields = [
        str(item).strip()
        for item in missing_fields
        if str(item).strip()
    ] or [
        "ablation_table",
        "component_comparison",
        "controlled_fairness_check",
    ]
    if "validator_status" not in focus_fields:
        focus_fields.append("validator_status")
    missing_text = ", ".join(
        field for field in focus_fields if field != "validator_status"
    ) or "unknown"
    return [
        "Stage 5 priority override: repair run_manifest stage_evidence and mirrored root artifacts before any paper-gate or completed-run claim.",
        f"Priority fields: {missing_text}.",
        render_stage_writer_contract(
            "stage5_component_ablation",
            mode="repair",
            focus_fields=focus_fields,
            compact=True,
        ),
        (
            "Keep fairness truthful: match candidate-pool budget, and do not claim identical aggregation arity when the single-template baseline selects one template."
        ),
        (
            "For component_comparison, use `consensus_no_gate` versus `single_template_baseline` for the branch effect and `gated_consensus_full` versus `consensus_no_gate` for the gate effect."
        ),
        (
            "Repair dataset_manifest.json.data_source for real-data provenance: keep source, dataset_name, "
            "and at least one of dataset_id, url, version, or citation."
        ),
        (
            "Repair top-level run_manifest.validation with validator_script, validation_report_path, "
            "validator_status, and validator_exit_code; do not leave this capture only under stage_evidence.validation."
        ),
        (
            "If these invalid manifests were emitted by a Stage 5 generator or helper, fix that emitting code before rerun "
            "so the next Stage 5 run writes the same fields automatically; do not rely on post-run JSON-only patches."
        ),
        (
            "After repair refresh the experiment-scoped Stage 5 metrics.json, dataset_manifest.json, run_manifest.json, "
            "and report.md so the canonical experiment root no longer reflects stale Stage 4 artifacts, rerun the stage-owned Stage 5 validator, "
            "persist the Stage 5 validation report inside the Stage 5 artifact directory, and stay "
            "on this repair target until the validator-backed Stage 5 contract passes."
        ),
    ]


def specialize_artifact_request_instruction(
    base_instruction: str,
    *,
    current_stage: str,
    phase_reason: str,
    next_action: str,
    state_evidence: dict[str, Any] | None = None,
) -> str:
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    follow_up_context = (
        normalized_state_evidence.get("follow_up_context", {})
        if isinstance(normalized_state_evidence.get("follow_up_context", {}), dict)
        else {}
    )
    stage_evidence_signals = (
        normalized_state_evidence.get("stage_evidence_signals", {})
        if isinstance(normalized_state_evidence.get("stage_evidence_signals", {}), dict)
        else {}
    )
    missing_fields = _normalize_text_list(
        stage_evidence_signals.get("run_manifest_stage_evidence_missing_fields", []),
        limit=6,
    )
    missing_artifacts = _normalize_text_list(
        normalized_state_evidence.get("missing_artifacts", []),
        limit=6,
    )
    invalid_artifacts = _normalize_text_list(
        normalized_state_evidence.get("invalid_artifacts", []),
        limit=6,
    )
    artifact_scope_id = _resolve_artifact_scope_id_from_state_evidence(
        normalized_state_evidence
    )
    target_action = _resolve_target_action(
        current_stage=current_stage,
        phase_reason=phase_reason,
        next_action=next_action,
        follow_up_context=follow_up_context,
        state_evidence=normalized_state_evidence,
    )

    lines = [str(base_instruction or "").strip()]
    lines.extend(
        _build_host_transition_judgment_lines(
            current_stage=current_stage,
            state_evidence=normalized_state_evidence,
        )
    )
    if str(follow_up_context.get("state_aware_route", "") or "").strip() == (
        "stage_contract_incomplete"
    ):
        lines.append(
            "Treat this as a state-aware retry against an incomplete stage contract, not a fresh run."
        )

    guidance = _TARGETED_ACTION_GUIDANCE.get(target_action, {})
    if guidance:
        lines.append("Targeted evidence requirement:")
        lines.append(str(guidance["artifact_requirement"]))
    else:
        lines.append("Targeted evidence requirement:")
        lines.append(
            "Regenerate the missing or invalid structured artifacts and machine-readable stage evidence before re-evaluating stage exit."
        )

    if missing_fields:
        lines.append(
            "Machine-readable stage evidence fields still missing: "
            + ", ".join(missing_fields)
            + "."
        )
    artifact_targets = _join_artifact_targets(missing_artifacts, invalid_artifacts)
    if artifact_targets:
        lines.append(f"Artifact files that still need repair: {artifact_targets}.")

    if _should_force_stage2_run_manifest_contract(
        current_stage=current_stage,
        target_action=target_action,
        missing_fields=missing_fields,
        missing_artifacts=missing_artifacts,
        invalid_artifacts=invalid_artifacts,
        follow_up_context=follow_up_context,
    ):
        lines.extend(
            _build_stage2_run_manifest_contract_lines(
                missing_fields=missing_fields,
                missing_artifacts=missing_artifacts,
                invalid_artifacts=invalid_artifacts,
                artifact_scope_id=artifact_scope_id,
            )
        )
    if _should_force_stage1_manifest_contract(
        current_stage=current_stage,
        missing_artifacts=missing_artifacts,
        invalid_artifacts=invalid_artifacts,
        follow_up_context=follow_up_context,
    ):
        lines.extend(_build_stage1_manifest_contract_lines())
    if _should_force_stage5_run_manifest_contract(
        current_stage=current_stage,
        target_action=target_action,
        missing_fields=missing_fields,
        invalid_artifacts=invalid_artifacts,
        follow_up_context=follow_up_context,
    ):
        lines.extend(
            _build_stage5_run_manifest_contract_lines(missing_fields=missing_fields)
        )

    if guidance:
        lines.append(
            "Anti-hallucination guard: "
            + str(guidance["anti_hallucination_guard"])
        )
    else:
        lines.append(
            "Anti-hallucination guard: Do not claim stage completion, paper readiness, novelty, "
            "improvement, or successful validation while required structured artifacts or stage "
            "evidence are still missing or invalid."
        )

    return "\n".join(line for line in lines if line.strip())


def specialize_implementation_review_instruction(
    base_instruction: str,
    *,
    current_stage: str,
    next_action: str = "",
    state_evidence: dict[str, Any] | None = None,
) -> str:
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    implementation_review = (
        normalized_state_evidence.get("implementation_review", {})
        if isinstance(normalized_state_evidence.get("implementation_review", {}), dict)
        else {}
    )
    missing_artifacts = _normalize_text_list(
        normalized_state_evidence.get("missing_artifacts", []),
        limit=6,
    )
    invalid_artifacts = _normalize_text_list(
        normalized_state_evidence.get("invalid_artifacts", []),
        limit=6,
    )
    stage_exit_gates = (
        normalized_state_evidence.get("stage_exit_gates", [])
        if isinstance(normalized_state_evidence.get("stage_exit_gates", []), list)
        else []
    )
    gate_status_map: dict[str, str] = {}
    for item in stage_exit_gates:
        if not isinstance(item, dict):
            continue
        gate_name = str(item.get("gate", "") or "").strip()
        gate_status = str(item.get("status", "") or "").strip()
        if gate_name and gate_status:
            gate_status_map[gate_name] = gate_status
    lines = [str(base_instruction or "").strip()]
    lines.append("Project-side reviewer feedback:")
    lines.append(f"- stage: {current_stage or 'unknown'}")
    lines.append("- verdict: revise")
    review_source = str(implementation_review.get("review_source", "") or "").strip()
    if review_source:
        lines.append(f"- review_source: {review_source}")
    lines.append("Project-side reviewer contract:")
    lines.append(build_project_reviewer_contract_for_llm())
    lines.append(
        "Immediate priority: revise the executable method path until the project-side reviewer can verify hypothesis-faithful execution."
    )
    if current_stage:
        lines.append(f"Current stage under review: {current_stage}.")
    if next_action:
        lines.append(f"Current required next_action: {next_action}.")
    if gate_status_map:
        gate_snapshot = ", ".join(
            f"{gate_name}={gate_status_map[gate_name]}"
            for gate_name in (
                "review_gate_ready",
                "artifact_validation_ready",
                "phase_sequence_ready",
                "validator_ready",
                "composed_exit_gate_ready",
            )
            if gate_name in gate_status_map
        )
        if gate_snapshot:
            lines.append(f"Current host gate snapshot: {gate_snapshot}.")
    if not missing_artifacts and not invalid_artifacts:
        lines.append(
            "Current host-side artifact status: no missing or invalid structured artifacts are recorded. "
            "Do not spend the next step on run_manifest schema cleanup, validator wiring, or report wording "
            "unless you first change the executable path and then regenerate truthful artifacts."
        )
    if bool(implementation_review.get("round_limit_reached", False)):
        lines.append(
            "Reviewer rounds are already exhausted. Treat the frozen reviewer findings below as the concrete blocker, "
            "not as permission to keep circling around generic artifact edits or to advance the stage."
        )
    summary = str(implementation_review.get("summary", "") or "").strip()
    if summary:
        lines.append(f"Reviewer summary: {summary}")
    blocking_issues = _normalize_text_list(
        implementation_review.get("blocking_issues", []),
        limit=4,
    )
    if blocking_issues:
        lines.append("Reviewer blocking issues:")
        lines.extend(f"- {item}" for item in blocking_issues)
    required_changes = _normalize_text_list(
        implementation_review.get("required_changes", []),
        limit=4,
    )
    if required_changes:
        lines.append("Required code changes:")
        lines.extend(f"- {item}" for item in required_changes)
    entrypoints = _normalize_text_list(
        implementation_review.get("entrypoints", []),
        limit=3,
    )
    if entrypoints:
        lines.append("Primary runnable entrypoint(s) under review:")
        lines.extend(f"- {item}" for item in entrypoints)
    evidence_paths = _normalize_text_list(
        implementation_review.get("evidence_paths", []),
        limit=3,
    )
    if evidence_paths:
        lines.append("Artifacts to refresh only after code changes:")
        lines.extend(f"- {item}" for item in evidence_paths)
    lines.append(
        "Do not focus on artifact wording, schema cleanup, or paper-gate language until the executable code path itself stops looking like a simple-fit or proxy implementation."
    )
    lines.append(
        "Only after the project-side reviewer passes should artifact completion regain priority."
    )
    lines.extend(_build_existing_file_update_guard_lines(current_stage))
    return "\n".join(line for line in lines if line.strip())


def specialize_repair_request_instruction(
    base_instruction: str,
    *,
    current_stage: str,
    next_action: str = "",
    latest_errors: list[str] | None = None,
    state_evidence: dict[str, Any] | None = None,
) -> str:
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    follow_up_context = (
        normalized_state_evidence.get("follow_up_context", {})
        if isinstance(normalized_state_evidence.get("follow_up_context", {}), dict)
        else {}
    )
    risk_flags = {
        str(item).strip()
        for item in normalized_state_evidence.get("risk_flags", [])
        if str(item).strip()
    }
    missing_artifacts = _normalize_text_list(
        normalized_state_evidence.get("missing_artifacts", []),
        limit=6,
    )
    invalid_artifacts = _normalize_text_list(
        normalized_state_evidence.get("invalid_artifacts", []),
        limit=6,
    )
    missing_fields = _normalize_text_list(
        (
            normalized_state_evidence.get("stage_evidence_signals", {})
            if isinstance(
                normalized_state_evidence.get("stage_evidence_signals", {}), dict
            )
            else {}
        ).get("run_manifest_stage_evidence_missing_fields", []),
        limit=6,
    )
    artifact_scope_id = _resolve_artifact_scope_id_from_state_evidence(
        normalized_state_evidence
    )
    target_action = _resolve_target_action(
        current_stage=current_stage,
        phase_reason="runtime_or_observation_error_detected",
        next_action=next_action,
        follow_up_context=follow_up_context,
        state_evidence=normalized_state_evidence,
    )
    should_specialize = bool(
        target_action
        or risk_flags.intersection(
            {
                "required_artifacts_missing",
                "artifact_validation_failed",
                "stage_evidence_gap_detected",
                "stage_summary_mismatch_detected",
                "follow_up_stage_contract_retry",
                "implementation_fit_review_blocked",
            }
        )
        or missing_fields
        or str(follow_up_context.get("state_aware_route", "") or "").strip()
    )
    if not should_specialize:
        return str(base_instruction or "").strip()
    lines = [str(base_instruction or "").strip()]
    lines.extend(
        _build_host_transition_judgment_lines(
            current_stage=current_stage,
            state_evidence=normalized_state_evidence,
        )
    )
    if str(follow_up_context.get("state_aware_route", "") or "").strip() == (
        "stage_contract_incomplete"
    ):
        lines.append(
            "This repair is on a state-aware retry path for an incomplete stage contract."
        )
    if latest_errors:
        excerpt = " | ".join(
            str(item).strip()[:180] for item in latest_errors if str(item).strip()
        )
        if excerpt:
            lines.append(f"Observed runtime error focus: {excerpt}.")
    if target_action in _TARGETED_ACTION_GUIDANCE:
        lines.append(
            "After the runtime fix, return to the targeted evidence task "
            f"`{target_action}` instead of stopping at a successful rerun."
        )
        lines.append(
            "Post-repair evidence requirement: "
            + _TARGETED_ACTION_GUIDANCE[target_action]["artifact_requirement"]
        )
        lines.append(
            "Anti-hallucination guard: A successful rerun or passing script execution is not enough by itself. "
            + _TARGETED_ACTION_GUIDANCE[target_action]["anti_hallucination_guard"]
        )
        artifact_targets = _join_artifact_targets(missing_artifacts, invalid_artifacts)
        if artifact_targets:
            lines.append(
                f"Artifact files that still need repair after the runtime fix: {artifact_targets}."
            )
        if _should_force_stage2_run_manifest_contract(
            current_stage=current_stage,
            target_action=target_action,
            missing_fields=missing_fields,
            missing_artifacts=missing_artifacts,
            invalid_artifacts=invalid_artifacts,
            follow_up_context=follow_up_context,
        ):
            lines.extend(
                _build_stage2_run_manifest_contract_lines(
                    missing_fields=missing_fields,
                    missing_artifacts=missing_artifacts,
                    invalid_artifacts=invalid_artifacts,
                    artifact_scope_id=artifact_scope_id,
                )
            )
        if _should_force_stage1_manifest_contract(
            current_stage=current_stage,
            missing_artifacts=missing_artifacts,
            invalid_artifacts=invalid_artifacts,
            follow_up_context=follow_up_context,
        ):
            lines.extend(_build_stage1_manifest_contract_lines())
        if _should_force_stage5_run_manifest_contract(
            current_stage=current_stage,
            target_action=target_action,
            missing_fields=missing_fields,
            invalid_artifacts=invalid_artifacts,
            follow_up_context=follow_up_context,
        ):
            lines.extend(
                _build_stage5_run_manifest_contract_lines(
                    missing_fields=missing_fields
                )
            )
    elif risk_flags.intersection(
        {
            "required_artifacts_missing",
            "artifact_validation_failed",
            "stage_evidence_gap_detected",
            "stage_summary_mismatch_detected",
        }
    ) or missing_fields:
        lines.append(
            "After the runtime fix, regenerate the missing structured artifacts and stage evidence before reporting success."
        )
        if missing_fields:
            lines.append(
                "Stage evidence fields still missing after repair target selection: "
                + ", ".join(missing_fields)
                + "."
            )
        if _should_force_stage2_run_manifest_contract(
            current_stage=current_stage,
            target_action=target_action,
            missing_fields=missing_fields,
            missing_artifacts=missing_artifacts,
            invalid_artifacts=invalid_artifacts,
            follow_up_context=follow_up_context,
        ):
            lines.extend(
                _build_stage2_run_manifest_contract_lines(
                    missing_fields=missing_fields,
                    missing_artifacts=missing_artifacts,
                    invalid_artifacts=invalid_artifacts,
                    artifact_scope_id=artifact_scope_id,
                )
            )
        if _should_force_stage1_manifest_contract(
            current_stage=current_stage,
            missing_artifacts=missing_artifacts,
            invalid_artifacts=invalid_artifacts,
            follow_up_context=follow_up_context,
        ):
            lines.extend(_build_stage1_manifest_contract_lines())
        if _should_force_stage5_run_manifest_contract(
            current_stage=current_stage,
            target_action=target_action,
            missing_fields=missing_fields,
            invalid_artifacts=invalid_artifacts,
            follow_up_context=follow_up_context,
        ):
            lines.extend(
                _build_stage5_run_manifest_contract_lines(
                    missing_fields=missing_fields
                )
            )
        lines.append(
            "Anti-hallucination guard: Do not treat a successful rerun, a green exit code, or a narrative explanation as proof that the structured scientific evidence contract is now satisfied."
        )
    lines.extend(_build_existing_file_update_guard_lines(current_stage))
    return "\n".join(line for line in lines if line.strip())


def specialize_continue_request_instruction(
    base_instruction: str,
    *,
    current_stage: str,
    next_action: str,
    state_evidence: dict[str, Any] | None = None,
) -> str:
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    follow_up_context = (
        normalized_state_evidence.get("follow_up_context", {})
        if isinstance(normalized_state_evidence.get("follow_up_context", {}), dict)
        else {}
    )
    missing_artifacts = _normalize_text_list(
        normalized_state_evidence.get("missing_artifacts", []),
        limit=6,
    )
    invalid_artifacts = _normalize_text_list(
        normalized_state_evidence.get("invalid_artifacts", []),
        limit=6,
    )
    missing_fields = _normalize_text_list(
        (
            normalized_state_evidence.get("stage_evidence_signals", {})
            if isinstance(
                normalized_state_evidence.get("stage_evidence_signals", {}),
                dict,
            )
            else {}
        ).get("run_manifest_stage_evidence_missing_fields", []),
        limit=6,
    )
    artifact_scope_id = _resolve_artifact_scope_id_from_state_evidence(
        normalized_state_evidence
    )
    risk_flags = {
        str(item).strip()
        for item in normalized_state_evidence.get("risk_flags", [])
        if str(item).strip()
    }
    target_action = _resolve_target_action(
        current_stage=current_stage,
        phase_reason="idle_round_threshold_reached_continue_instruction_sent",
        next_action=next_action,
        follow_up_context=follow_up_context,
        state_evidence=normalized_state_evidence,
    )
    if not (
        target_action
        or risk_flags.intersection(
            {
                "stage_evidence_gap_detected",
                "required_artifacts_missing",
                "artifact_validation_failed",
                "stage_summary_mismatch_detected",
                "follow_up_stage_contract_retry",
                "implementation_fit_review_blocked",
            }
        )
        or str(follow_up_context.get("state_aware_route", "") or "").strip()
    ):
        return str(base_instruction or "").strip()

    lines = [str(base_instruction or "").strip()]
    lines.extend(
        _build_host_transition_judgment_lines(
            current_stage=current_stage,
            state_evidence=normalized_state_evidence,
        )
    )
    if str(follow_up_context.get("state_aware_route", "") or "").strip() == (
        "stage_contract_incomplete"
    ):
        lines.append(
            "This continue nudge is for a state-aware retry against an incomplete stage contract, not for generic forward progress."
        )
    if target_action in _TARGETED_ACTION_GUIDANCE:
        lines.append(
            "Immediate continue target: focus the next autonomous step on "
            f"`{target_action}`."
        )
        lines.append(
            "Targeted evidence requirement: "
            + _TARGETED_ACTION_GUIDANCE[target_action]["artifact_requirement"]
        )
        lines.append(
            "Anti-hallucination guard: "
            + _TARGETED_ACTION_GUIDANCE[target_action]["anti_hallucination_guard"]
        )
    elif "stage_summary_mismatch_detected" in risk_flags:
        lines.append(
            "Immediate continue target: reconcile the structured stage summary with actual artifacts and stage evidence before any transition claim."
        )
        lines.append(
            "Anti-hallucination guard: Do not treat stale summaries, checkpoint notes, or optimistic status text as authoritative when they conflict with current structured artifacts."
        )
    else:
        lines.append(
            "Immediate continue target: close the remaining structured artifact or stage-evidence gaps before any completion claim."
        )
        lines.append(
            "Anti-hallucination guard: Do not summarize progress as completion, readiness, or validated scientific evidence while structured gaps remain open."
        )
    if _should_force_stage2_run_manifest_contract(
        current_stage=current_stage,
        target_action=target_action,
        missing_fields=missing_fields,
        missing_artifacts=missing_artifacts,
        invalid_artifacts=invalid_artifacts,
        follow_up_context=follow_up_context,
    ):
        lines.extend(
            _build_stage2_run_manifest_contract_lines(
                missing_fields=missing_fields,
                missing_artifacts=missing_artifacts,
                invalid_artifacts=invalid_artifacts,
                artifact_scope_id=artifact_scope_id,
            )
        )
    if _should_force_stage1_manifest_contract(
        current_stage=current_stage,
        missing_artifacts=missing_artifacts,
        invalid_artifacts=invalid_artifacts,
        follow_up_context=follow_up_context,
    ):
        lines.extend(_build_stage1_manifest_contract_lines())
    if _should_force_stage5_run_manifest_contract(
        current_stage=current_stage,
        target_action=target_action,
        missing_fields=missing_fields,
        invalid_artifacts=invalid_artifacts,
        follow_up_context=follow_up_context,
    ):
        lines.extend(
            _build_stage5_run_manifest_contract_lines(
                missing_fields=missing_fields
            )
        )
    return "\n".join(line for line in lines if line.strip())


def specialize_stage_transition_instruction(
    base_instruction: str,
    *,
    current_stage: str,
    next_stage: str,
    next_action: str,
    state_evidence: dict[str, Any] | None = None,
    transition_mode: str = "boundary_transition",
) -> str:
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    stage_consistency = (
        normalized_state_evidence.get("stage_consistency", {})
        if isinstance(normalized_state_evidence.get("stage_consistency", {}), dict)
        else {}
    )
    follow_up_context = (
        normalized_state_evidence.get("follow_up_context", {})
        if isinstance(normalized_state_evidence.get("follow_up_context", {}), dict)
        else {}
    )
    host_transition_gate = (
        normalized_state_evidence.get("host_transition_gate", {})
        if isinstance(normalized_state_evidence.get("host_transition_gate", {}), dict)
        else {}
    )
    host_next_action = str(
        stage_consistency.get("host_next_recommended_action", "") or ""
    ).strip()
    host_transition_route_reason = str(
        host_transition_gate.get("route_reason", "") or ""
    ).strip()
    mismatches = _normalize_text_list(stage_consistency.get("mismatches", []), limit=3)
    stage_phase_sequence = (
        normalized_state_evidence.get("stage_phase_sequence", {})
        if isinstance(normalized_state_evidence.get("stage_phase_sequence", {}), dict)
        else {}
    )
    recorded_sequence = _normalize_text_list(
        stage_phase_sequence.get("recorded_sequence", []),
        limit=3,
    )
    next_expected_phase = str(
        stage_phase_sequence.get("next_expected_phase", "") or ""
    ).strip()
    risk_flags = {
        str(item).strip()
        for item in normalized_state_evidence.get("risk_flags", [])
        if str(item).strip()
    }
    should_specialize = bool(
        transition_mode != "boundary_transition"
        or host_next_action
        or mismatches
        or follow_up_context
    )
    if not should_specialize:
        return str(base_instruction or "").strip()

    def _transition_gate_focus(raw_next_action: Any) -> str:
        normalized_next_action = str(raw_next_action or "").strip()
        if normalized_next_action.startswith("complete_") or normalized_next_action in {
            "return_structured_experiment_result",
            "completed",
        }:
            return "report_current_stage_transition_evidence_and_wait"
        return normalized_next_action or "report_current_stage_transition_evidence_and_wait"

    lines = [str(base_instruction or "").strip()]
    if transition_mode == "phase_gate_pass":
        lines.append(
            build_host_transition_route_reason_prefix(
                current_stage=current_stage,
                route_reason=host_transition_route_reason
                or "transition_ready",
            )
        )
        lines.append(
            "Transition gate guard: this instruction only clears the current-stage "
            "stage_transition gate. It is not permission to enter the next stage yet."
        )
        lines.append(
            "Do not add `stage_transition` to STAGE_PHASE_SEQUENCE.json, "
            "host-side transition tracking files, or run_manifest.json yourself. "
            "Report the evidence and then wait for an explicit host-side boundary transition instruction."
        )
        if host_next_action:
            lines.append(
                "Host summary alignment while the current stage remains active: "
                f"`{host_next_action}`."
            )
        if mismatches:
            lines.append(
                "Structured consistency warning to resolve before any boundary move: "
                + mismatches[0]
                + "."
            )
        if next_action:
            lines.append(
                "Immediate focus remains `"
                + _transition_gate_focus(next_action)
                + "` until the supervisor sends the actual boundary transition."
            )
        lines.extend(_build_existing_file_update_guard_lines(current_stage))
        return "\n".join(line for line in lines if line.strip())

    if transition_mode == "phase_gate_blocked":
        blocker_lines: list[str] = []
        lines.append(
            build_host_transition_route_reason_prefix(
                current_stage=current_stage,
                route_reason=host_transition_route_reason or "stage_transition",
            )
        )
        if "implementation_fit_review_blocked" in risk_flags:
            blocker_lines.append(
                "Project-side implementation review is still blocking stage exit."
            )
        if "artifact_validation_failed" in risk_flags:
            blocker_lines.append(
                "Artifact validation is not yet in a confirmed pass state for the current stage."
            )
        if "required_artifacts_missing" in risk_flags:
            blocker_lines.append(
                "Required canonical artifacts are still missing or invalid."
            )
        if "stage_evidence_gap_detected" in risk_flags:
            blocker_lines.append(
                "Structured current-stage evidence is still incomplete or inconsistent."
            )
        if "follow_up_stage_contract_retry" in risk_flags:
            blocker_lines.append(
                "The host summary still requires another current-stage review or validation cycle."
            )
        if not blocker_lines and recorded_sequence:
            blocker_lines.append(
                "Recorded exit phases so far: " + ", ".join(recorded_sequence) + "."
            )
        if not blocker_lines and next_expected_phase:
            blocker_lines.append(
                f"The next host-confirmed required phase is `{next_expected_phase}`."
            )
        if not blocker_lines:
            blocker_lines.append(
                "The host cannot yet confirm that this stage has fully completed at least one "
                "`implementation_review` plus `stage_transition` cycle."
            )
        lines.append(
            "Transition gate result: blocked. Do not record `stage_transition` as complete yet."
        )
        lines.append(
            "Do not edit STAGE_PHASE_SEQUENCE.json, host-side transition tracking files, or run_manifest.json to add `stage_transition` yourself."
        )
        lines.extend("Blocking reason: " + item for item in blocker_lines[:3])
        lines.append(
            "Resolution path: reconnect with the host-side supervisor and let it reissue the "
            "needed current-stage review or artifact-contract repair instruction(s) for this stage "
            "instead of improvising a boundary transition."
        )
        if host_next_action:
            lines.append(f"Host summary alignment: `{host_next_action}`.")
        if mismatches:
            lines.append("Structured consistency warning: " + mismatches[0] + ".")
        if next_action:
            lines.append(
                "Immediate focus stays `"
                + _transition_gate_focus(next_action)
                + "` or the reissued host review instruction, not next-stage work."
            )
        lines.extend(_build_existing_file_update_guard_lines(current_stage))
        return "\n".join(line for line in lines if line.strip())

    lines.append(
        build_host_transition_route_reason_prefix(
            current_stage=current_stage,
            route_reason=host_transition_route_reason or "transition_ready",
        )
    )
    lines.append(
        "Transition guard: this supervisor instruction authorizes only the boundary move from "
        f"`{current_stage or 'current_stage'}` to `{next_stage or 'next_stage'}`."
    )
    lines.append(
        "Anti-hallucination guard: Do not treat stage-transition approval as permission to claim "
        "completed-run packaging, paper readiness, or satisfaction of the next stage contract before the next stage evidence is actually produced."
    )
    if host_next_action:
        lines.append(
            "Host summary alignment to preserve across the transition: "
            f"`{host_next_action}`."
        )
    if mismatches:
        lines.append(
            "Structured consistency warning to carry forward: "
            + mismatches[0]
            + "."
        )
    if next_action:
        lines.append(
            "Immediate next-stage focus remains `"
            + str(next_action).strip()
            + "`, not a generic completion summary."
        )
    lines.extend(_build_existing_file_update_guard_lines(next_stage or current_stage))
    return "\n".join(line for line in lines if line.strip())


def specialize_finalize_request_instruction(
    base_instruction: str,
    *,
    current_stage: str,
    phase_reason: str,
    next_action: str,
    state_evidence: dict[str, Any] | None = None,
) -> str:
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    stage_consistency = (
        normalized_state_evidence.get("stage_consistency", {})
        if isinstance(normalized_state_evidence.get("stage_consistency", {}), dict)
        else {}
    )
    follow_up_context = (
        normalized_state_evidence.get("follow_up_context", {})
        if isinstance(normalized_state_evidence.get("follow_up_context", {}), dict)
        else {}
    )
    risk_flags = {
        str(item).strip()
        for item in normalized_state_evidence.get("risk_flags", [])
        if str(item).strip()
    }
    host_next_action = str(
        stage_consistency.get("host_next_recommended_action", "") or ""
    ).strip()
    mismatches = _normalize_text_list(stage_consistency.get("mismatches", []), limit=3)
    should_specialize = bool(
        host_next_action
        or mismatches
        or follow_up_context
        or risk_flags.intersection(
            {
                "stage_summary_mismatch_detected",
                "follow_up_stage_contract_retry",
                "implementation_fit_review_blocked",
            }
        )
    )
    if not should_specialize:
        return str(base_instruction or "").strip()

    lines = [str(base_instruction or "").strip()]
    lines.append(
        "Finalize guard: treat this as a structured packaging or completion-check instruction for "
        f"`{current_stage or 'current_stage'}`, not as permission to invent missing evidence."
    )
    lines.append(
        "Anti-hallucination guard: Only package or summarize results that are backed by persisted structured artifacts. "
        "Do not elevate checkpoint notes, resume context, or host summaries into claimed scientific evidence."
    )
    if phase_reason:
        lines.append(
            "Current finalize trigger reason: `" + str(phase_reason).strip() + "`."
        )
    if host_next_action:
        lines.append(
            "Host summary alignment before final packaging: resolve `"
            + host_next_action
            + "` or explain it with structured evidence."
        )
    if mismatches:
        lines.append(
            "Structured consistency must be reconciled before final packaging: "
            + mismatches[0]
            + "."
        )
    follow_up_route = str(follow_up_context.get("state_aware_route", "") or "").strip()
    if follow_up_route:
        lines.append(
            "Follow-up specialization still in force during finalize review: `"
            + follow_up_route
            + "`."
        )
    if next_action:
        lines.append(
            "If packaging is not justified yet, fall back to the concrete next action `"
            + str(next_action).strip()
            + "` instead of writing a generic completion narrative."
        )
    return "\n".join(line for line in lines if line.strip())


def _resolve_target_action(
    *,
    current_stage: str,
    phase_reason: str,
    next_action: str,
    follow_up_context: dict[str, Any],
    state_evidence: dict[str, Any] | None = None,
) -> str:
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    stage_evidence_signals = (
        normalized_state_evidence.get("stage_evidence_signals", {})
        if isinstance(normalized_state_evidence.get("stage_evidence_signals", {}), dict)
        else {}
    )
    stage_consistency = (
        normalized_state_evidence.get("stage_consistency", {})
        if isinstance(normalized_state_evidence.get("stage_consistency", {}), dict)
        else {}
    )
    preferred_next_action = str(
        stage_consistency.get("host_next_recommended_action", "") or next_action or ""
    ).strip()
    target_action = resolve_targeted_stage_action(
        current_stage,
        next_action=preferred_next_action,
        follow_up_context=follow_up_context,
        run_manifest_missing_fields=_normalize_text_list(
            stage_evidence_signals.get("run_manifest_stage_evidence_missing_fields", []),
            limit=6,
        ),
        phase_reason=phase_reason,
    )
    if target_action in _TARGETED_ACTION_GUIDANCE:
        return target_action

    parsed_evidence = (
        stage_evidence_signals.get("parsed_evidence", {})
        if isinstance(stage_evidence_signals.get("parsed_evidence", {}), dict)
        else {}
    )
    artifact_readiness = (
        normalized_state_evidence.get("artifact_readiness", {})
        if isinstance(normalized_state_evidence.get("artifact_readiness", {}), dict)
        else {}
    )
    run_manifest_stage_evidence_ready = bool(
        stage_evidence_signals.get("run_manifest_stage_evidence_ready", False)
    )
    run_manifest_stage_evidence_missing_fields = _normalize_text_list(
        stage_evidence_signals.get("run_manifest_stage_evidence_missing_fields", []),
        limit=6,
    )
    artifact_validation_ready = str(
        parsed_evidence.get("artifact_validation_ready", "") or ""
    ).strip().lower()
    validator_ready = str(parsed_evidence.get("validator_ready", "") or "").strip().lower()
    run_manifest_ready = artifact_readiness.get("run_manifest_ready", None)
    if (
        str(current_stage or "").strip() == "stage5_component_ablation"
        and str(phase_reason or "").strip()
        == "stage5_component_ablation_phase_sequence_missing_artifact_validation"
        and (
            (
                artifact_validation_ready in {"false", "blocked", "pending"}
                and validator_ready in {"false", "blocked", "pending"}
            )
            or (
                not artifact_validation_ready
                and not validator_ready
                and run_manifest_stage_evidence_ready
                and not run_manifest_stage_evidence_missing_fields
                and isinstance(run_manifest_ready, bool)
                and not run_manifest_ready
            )
        )
    ):
        return "finalize_stage5_validation_capture"
    return ""


def _normalize_text_list(value: Any, *, limit: int | None = None) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized = [str(item).strip() for item in value if str(item).strip()]
    if limit is not None:
        return normalized[:limit]
    return normalized


def _join_artifact_targets(
    missing_artifacts: list[str],
    invalid_artifacts: list[str],
) -> str:
    targets: list[str] = []
    if missing_artifacts:
        targets.append("missing=" + ",".join(missing_artifacts))
    if invalid_artifacts:
        targets.append("invalid=" + ",".join(invalid_artifacts))
    return "; ".join(targets)


def _resolve_artifact_scope_id_from_state_evidence(
    state_evidence: dict[str, Any] | None,
) -> str:
    normalized_state_evidence = (
        state_evidence if isinstance(state_evidence, dict) else {}
    )
    runtime_config = (
        normalized_state_evidence.get("current_stage_runtime_config", {})
        if isinstance(
            normalized_state_evidence.get("current_stage_runtime_config", {}),
            dict,
        )
        else {}
    )
    artifact_scope_id = str(runtime_config.get("artifact_scope_id", "") or "").strip()
    if artifact_scope_id:
        return artifact_scope_id
    artifact_schema = (
        runtime_config.get("artifact_schema", {})
        if isinstance(runtime_config.get("artifact_schema", {}), dict)
        else {}
    )
    for value in (
        artifact_schema.get("experiment_results_dir", ""),
        artifact_schema.get("stage_artifact_dir", ""),
        artifact_schema.get("stage_generated_dir", ""),
    ):
        scope_id = try_extract_artifact_scope_id(value)
        if scope_id:
            return scope_id
    return ""
