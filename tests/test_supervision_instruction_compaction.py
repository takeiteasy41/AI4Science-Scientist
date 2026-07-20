from agents.supervision_engine import SupervisionEngine
from agents.supervision_instruction_specializer import (
    _build_existing_file_update_guard_lines,
    _build_stage1_manifest_contract_lines,
    _build_stage2_run_manifest_contract_lines,
    _build_stage5_run_manifest_contract_lines,
    specialize_artifact_request_instruction,
    specialize_continue_request_instruction,
    specialize_implementation_review_instruction,
    specialize_repair_request_instruction,
    specialize_stage_transition_instruction,
)
from core.artifact_validator import build_stage_artifact_validation_contract
from core.stage_runtime_config import build_stage_runtime_config
from core.project_reviewer_contract import (
    build_project_reviewer_contract_for_llm,
    build_project_reviewer_contract_text,
)
from core.state_evidence import (
    append_state_aware_priority_summary,
    build_state_evidence,
)


def _build_state_evidence_fixture():
    stage_state = {
        "current_stage": "stage2_real_dataset_validation",
        "candidate_next_stage": "stage2_real_dataset_validation",
        "next_action": "document_hypothesis_faithful_validation",
        "current_stage_exit_ready": False,
        "stage_transition_candidate": False,
        "completed_stages": ["stage1_basic_validation"],
        "stage_status": {
            "stage2_real_dataset_validation": {
                "status": "in_progress",
                "evidence": [
                    "artifact_validation_ready=false",
                    "run_manifest_stage_evidence_ready=false",
                    "phase_sequence_ready=false",
                ],
            }
        },
    }
    artifact_probe = {
        "ready": False,
        "missing": ["run_manifest_json", "report_md"],
        "invalid": [],
        "details": {
            "run_manifest_json": {
                "present": False,
                "ready": False,
                "path": "/workspace/project/results/run_manifest.json",
                "stage_evidence_missing_fields": [
                    "stage2_artifact_validation",
                    "hypothesis_faithful_validation",
                ],
            },
            "report_md": {
                "present": False,
                "ready": False,
                "path": "/workspace/project/results/report.md",
            },
        },
    }
    experiment_state_summary = {
        "host_transition_gate": {
            "current_stage": "stage2_real_dataset_validation",
            "candidate_next_stage": "stage3_systematic_tuning",
            "next_action": "document_hypothesis_faithful_validation",
            "stage_transition_candidate": False,
            "gate_status": "blocked",
            "route_reason": "artifact_contract_incomplete",
            "missing_required_phase_records": ["stage_transition"],
        },
        "supervision_state": {
            "current_phase": "artifact_validation",
            "resume_context": {
                "follow_up_intent": "stage2_artifact_repair",
                "recommended_next_action": "document_hypothesis_faithful_validation",
                "state_aware_route": "stage_contract_incomplete",
            },
        }
    }
    state_evidence = build_state_evidence(
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        latest_errors=[],
        experiment_state_summary=experiment_state_summary,
    )
    return stage_state, artifact_probe, experiment_state_summary, state_evidence


def test_compact_follow_up_instruction_replaces_repeated_boilerplate_with_short_guards():
    _, _, _, state_evidence = _build_state_evidence_fixture()
    raw_instruction = "\n".join(
        [
            "The current stage does not yet satisfy the artifact contract.",
            "You should keep your own autonomy for planning, implementation, tool selection, and debugging.",
            (
                "Do not call the Finish tool, end the run, or declare the stage complete unless "
                "the external supervisor explicitly approves stage exit or completed-run packaging. "
                "If you think the current stage contract is satisfied, report the evidence and wait "
                "for the next supervisor instruction."
            ),
            "Keep the experiment-scoped results root pinned to the current stage until the supervisor records the current stage transition.",
            "While stage2_real_dataset_validation is still active, experiment-scoped canonical metrics/report/manifests and STAGE_PHASE_SEQUENCE.json must continue to describe stage2_real_dataset_validation, not a later stage.",
            "If you prepare stage3_systematic_tuning early, keep those files under the experiment-scoped stage3 and stage3/generated directories only.",
            "Do not mirror stage3_systematic_tuning artifacts or entrypoints into the experiment-scoped results root until the supervisor confirms the transition out of stage2_real_dataset_validation.",
            "Immediate focus: document_hypothesis_faithful_validation.",
            "After repairing the JSON, rerun `python /workspace/project/results/stage2/validate_stage2_artifacts.py` and persist the passing report.",
        ]
    )
    legacy_instruction = append_state_aware_priority_summary(
        raw_instruction,
        state_evidence=state_evidence,
    )

    compact_instruction = SupervisionEngine.compact_follow_up_instruction(
        raw_instruction,
        state_evidence=state_evidence,
    )

    assert len(compact_instruction) < len(legacy_instruction)
    assert "Follow-up snapshot:" in compact_instruction
    assert "State-aware priority snapshot:" not in compact_instruction
    assert "- review=" not in compact_instruction
    assert "- phase_sequence=" not in compact_instruction
    assert "- risk_flags=" not in compact_instruction
    assert "- context=" in compact_instruction
    assert "route:stage_contract_incomplete" in compact_instruction
    assert "transition_route:artifact_contract_incomplete" in compact_instruction
    assert (
        "Do not finish or declare stage completion until the supervisor explicitly approves."
        in compact_instruction
    )
    assert (
        "Keep the experiment-scoped results root pinned to the active stage until the supervisor confirms a transition."
        in compact_instruction
    )
    assert (
        "Preserve your own planning, tool, coding, and debugging autonomy."
        in compact_instruction
    )
    assert "Immediate focus: document_hypothesis_faithful_validation." in compact_instruction
    assert "validate_stage2_artifacts.py" in compact_instruction
    assert compact_instruction.count("Do not finish or declare stage completion") == 1


def test_state_evidence_prefers_follow_up_plan_over_legacy_resume_context():
    stage_state, artifact_probe, experiment_state_summary, _ = _build_state_evidence_fixture()
    experiment_state_summary["follow_up_experiment_plan"] = {
        "plan_type": "resume_stage_contract_retry",
        "start_stage": "stage2_real_dataset_validation",
        "recommended_next_action": "complete_stage2_real_dataset_validation",
        "state_aware_route": "stage_contract_incomplete",
        "reason": "complete_stage2_real_dataset_validation",
    }

    state_evidence = build_state_evidence(
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        latest_errors=[],
        experiment_state_summary=experiment_state_summary,
    )

    assert state_evidence["follow_up_context"] == {
        "requested_stage": "stage2_real_dataset_validation",
        "follow_up_intent": "resume_stage_contract_retry",
        "recommended_next_action": "complete_stage2_real_dataset_validation",
        "state_aware_route": "stage_contract_incomplete",
    }


def test_state_evidence_prefers_host_retry_plan_summary_over_legacy_resume_context():
    stage_state, artifact_probe, experiment_state_summary, _ = _build_state_evidence_fixture()
    experiment_state_summary["host_retry_plan_summary"] = {
        "current_stage": "stage2_real_dataset_validation",
        "follow_up_intent": "resume_stage_contract_retry",
        "recommended_next_action": "document_real_dataset_validation_gap",
        "state_aware_route": "stage_contract_incomplete",
    }

    state_evidence = build_state_evidence(
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        latest_errors=[],
        experiment_state_summary=experiment_state_summary,
    )

    assert state_evidence["follow_up_context"] == {
        "requested_stage": "stage2_real_dataset_validation",
        "follow_up_intent": "resume_stage_contract_retry",
        "recommended_next_action": "document_real_dataset_validation_gap",
        "state_aware_route": "stage_contract_incomplete",
    }


def test_dispatch_request_emits_compact_source_labeled_follow_up_instruction():
    stage_state, artifact_probe, experiment_state_summary, state_evidence = (
        _build_state_evidence_fixture()
    )
    raw_instruction = "\n".join(
        [
            "The current stage does not yet satisfy the artifact contract.",
            "You should keep your own autonomy for planning, implementation, tool selection, and debugging.",
            (
                "Do not call the Finish tool, end the run, or declare the stage complete unless "
                "the external supervisor explicitly approves stage exit or completed-run packaging. "
                "If you think the current stage contract is satisfied, report the evidence and wait "
                "for the next supervisor instruction."
            ),
            "Keep the experiment-scoped results root pinned to the current stage until the supervisor records the current stage transition.",
            "While stage2_real_dataset_validation is still active, experiment-scoped canonical metrics/report/manifests and STAGE_PHASE_SEQUENCE.json must continue to describe stage2_real_dataset_validation, not a later stage.",
            "Immediate focus: document_hypothesis_faithful_validation.",
            "After repairing the JSON, rerun `python /workspace/project/results/stage2/validate_stage2_artifacts.py` and persist the passing report.",
        ]
    )
    dispatched_actions = []
    legacy_prefixed = SupervisionEngine.prefix_instruction_source(
        append_state_aware_priority_summary(
            raw_instruction,
            state_evidence=state_evidence,
        ),
        "artifact_validation",
    )

    result = SupervisionEngine.dispatch_request(
        run_id="run-1",
        supervision_state={},
        supervision_gate={
            "can_dispatch": True,
            "waiting_for_task_visible": True,
            "execution_status": "paused",
            "reason": "agent_idle_waiting_for_task",
        },
        round_idx=1,
        request={
            "intent": "request_artifacts",
            "fallback_text": raw_instruction,
            "deferred_reason": "artifact_request_deferred_until_agent_idle",
            "phase": "",
            "phase_reason": "stage2_hypothesis_faithful_validation_gap_detected",
        },
        stage_state=stage_state,
        artifact_probe=artifact_probe,
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        paper_entry_policy="stage5_only",
        latest_message="",
        latest_errors=[],
        experiment_state_summary=experiment_state_summary,
        can_dispatch_instruction=SupervisionEngine.can_dispatch_supervision_instruction,
        transition_phase=lambda state, **kwargs: None,
        resolve_decision=lambda **kwargs: {"instruction": raw_instruction},
        try_control_run=lambda action: dispatched_actions.append(action) or True,
        record_decision=lambda *args, **kwargs: None,
        apply_decision=lambda stage_state, decision: stage_state,
    )

    assert result["handled"] is True
    assert result["dispatched"] is True
    assert dispatched_actions[0]["text"].startswith("[host-side supervisor] ")
    assert len(dispatched_actions[0]["text"]) < len(legacy_prefixed)
    assert "Follow-up snapshot:" in dispatched_actions[0]["text"]
    assert "State-aware priority snapshot:" not in dispatched_actions[0]["text"]
    assert "- review=" not in dispatched_actions[0]["text"]
    assert "- phase_sequence=" not in dispatched_actions[0]["text"]
    assert "- risk_flags=" not in dispatched_actions[0]["text"]
    assert "- context=" in dispatched_actions[0]["text"]
    assert "transition_route:artifact_contract_incomplete" in dispatched_actions[0]["text"]
    assert (
        "Do not finish or declare stage completion until the supervisor explicitly approves."
        in dispatched_actions[0]["text"]
    )
    assert "Immediate focus: document_hypothesis_faithful_validation." in dispatched_actions[0]["text"]
    assert "validate_stage2_artifacts.py" in dispatched_actions[0]["text"]


def test_existing_file_update_guard_is_compact_but_preserves_in_place_update_semantics():
    guard_lines = _build_existing_file_update_guard_lines("stage2_real_dataset_validation")

    assert len(guard_lines) == 1
    guard_text = guard_lines[0]
    assert "File-update guard:" in guard_text
    assert "current experiment-scoped stage artifact and generated directories" in guard_text
    assert "dataset_manifest.json" in guard_text
    assert "run_manifest.json" in guard_text
    assert "report.md" in guard_text
    assert "runnable entrypoint" in guard_text
    assert "update existing stage-owned files in place" in guard_text
    assert "do not use create-only writes on existing paths" in guard_text


def test_specialized_follow_up_instructions_reuse_compact_existing_file_update_guard():
    state_evidence = {
        "follow_up_context": {"state_aware_route": "stage_contract_incomplete"},
        "stage_evidence_signals": {
            "run_manifest_stage_evidence_missing_fields": ["validator_status"]
        },
        "risk_flags": ["stage_evidence_gap_detected"],
        "invalid_artifacts": [],
        "missing_artifacts": [],
        "implementation_review": {
            "summary": "Executable path still behaves like a proxy.",
            "blocking_issues": ["Entrypoint still dispatches the proxy flow."],
            "required_changes": ["Switch the runnable path to the stage-owned implementation."],
            "entrypoints": ["/workspace/project/results/stage1/generated/run.py"],
            "evidence_paths": ["/workspace/project/results/stage1/run_manifest.json"],
        },
        "stage_consistency": {
            "host_next_recommended_action": "transition_to_stage2"
        },
    }

    repair_text = specialize_repair_request_instruction(
        "Diagnose the failure, repair, and rerun.",
        current_stage="stage1_basic_validation",
        next_action="generate_missing_stage1_artifacts",
        latest_errors=["create failed: file exists"],
        state_evidence=state_evidence,
    )
    transition_text = specialize_stage_transition_instruction(
        "Prepare the stage transition package.",
        current_stage="stage1_basic_validation",
        next_stage="stage2_real_dataset_validation",
        next_action="transition_to_stage2",
        state_evidence=state_evidence,
    )

    for text in (repair_text, transition_text):
        assert text.count("File-update guard:") == 1
        assert "update existing stage-owned files in place" in text
        assert "do not use create-only writes on existing paths" in text
        assert "Treat /workspace/project/results" not in text
        assert "Do not call a create-only file write on an existing path" not in text


def test_implementation_review_specializer_reuses_compact_reviewer_contract():
    state_evidence = {
        "missing_artifacts": [],
        "invalid_artifacts": [],
        "implementation_review": {
            "review_source": "llm",
            "summary": "Executable path still behaves like a proxy.",
            "blocking_issues": ["Entrypoint still dispatches the proxy flow."],
            "required_changes": [
                "Switch the runnable path to the stage-owned implementation."
            ],
            "entrypoints": ["/workspace/project/results/stage2/generated/run.py"],
            "evidence_paths": ["/workspace/project/results/stage2/run_manifest.json"],
        },
        "stage_exit_gates": [
            {"gate": "review_gate_ready", "status": "blocked"},
            {"gate": "artifact_validation_ready", "status": "pending"},
            {"gate": "phase_sequence_ready", "status": "pending"},
            {"gate": "validator_ready", "status": "pending"},
            {"gate": "composed_exit_gate_ready", "status": "pending"},
        ],
    }

    full_contract = build_project_reviewer_contract_text()
    compact_contract = build_project_reviewer_contract_for_llm()
    text = specialize_implementation_review_instruction(
        "Implementation review remains blocked.",
        current_stage="stage2_real_dataset_validation",
        next_action="revise_hypothesis_faithful_implementation",
        state_evidence=state_evidence,
    )

    assert len(compact_contract) < len(full_contract)
    assert "Project-side reviewer contract:" in text
    assert compact_contract in text
    assert full_contract not in text
    assert "Reviewer goal:" in text
    assert "Must check:" in text
    assert "Do not fail solely for:" in text
    assert "Verdicts: pass =" in text
    assert "Contract version:" not in text
    assert "Required reviewer output format:" not in text


def test_stage2_run_manifest_contract_lines_are_compact_but_preserve_schema_and_validator_requirements():
    contract_text = "\n".join(
        _build_stage2_run_manifest_contract_lines(
            missing_fields=[
                "stage2_artifact_validation",
                "hypothesis_faithful_validation",
            ],
            missing_artifacts=["run_manifest_json", "report_md"],
            invalid_artifacts=["dataset_manifest_json"],
        )
    )

    assert len(contract_text) < 2300
    assert "Stage 2 priority override:" in contract_text
    assert "Priority fields: stage2_artifact_validation, hypothesis_faithful_validation." in contract_text
    assert "Priority files: dataset_manifest_json, run_manifest_json, report_md." in contract_text
    assert "Repair writer contract (stage2_real_dataset_validation):" in contract_text
    assert "stage_evidence.stage2_artifact_validation" in contract_text
    assert "stage_evidence.hypothesis_faithful_validation" in contract_text
    assert "validation_capture: stage_evidence.stage2_artifact_validation" in contract_text
    assert "/workspace/project/results/stage2/validate_stage2_artifacts.py" in contract_text
    assert "/workspace/project/results/stage2/run_manifest.json" in contract_text
    assert "/workspace/project/results/stage2/generated/" in contract_text
    assert "Patch a Stage 2 entrypoint or writer under" in contract_text
    assert "validator_status='passed'" in contract_text
    assert "validator_exit_code=0" in contract_text
    assert "core_hypothesis_components" in contract_text
    assert "executed_components" in contract_text
    assert "proxy_or_placeholder_components=[]" in contract_text
    assert "experiment-scoped canonical run_manifest" in contract_text
    assert "JSON-only patches" in contract_text
    assert "dataset_manifest.json, run_manifest.json, and report.md to the experiment-scoped canonical root" in contract_text
    assert "Validator contract:" not in contract_text
    assert "Hypothesis-faithful contract:" not in contract_text


def test_stage2_artifact_and_continue_specializers_reuse_compact_run_manifest_contract():
    state_evidence = {
        "missing_artifacts": ["run_manifest_json", "report_md"],
        "invalid_artifacts": [],
        "stage_evidence_signals": {
            "run_manifest_stage_evidence_missing_fields": [
                "stage2_artifact_validation",
                "hypothesis_faithful_validation",
            ]
        },
        "follow_up_context": {
            "state_aware_route": "stage_contract_incomplete",
            "recommended_next_action": "document_hypothesis_faithful_validation",
        },
        "risk_flags": [
            "stage_evidence_gap_detected",
            "follow_up_stage_contract_retry",
        ],
    }

    artifact_text = specialize_artifact_request_instruction(
        "Repair the missing structured artifacts and stay on the current stage until the validator-backed contract passes.",
        current_stage="stage2_real_dataset_validation",
        phase_reason="stage2_hypothesis_faithful_validation_gap_detected",
        next_action="document_hypothesis_faithful_validation",
        state_evidence=state_evidence,
    )
    continue_text = specialize_continue_request_instruction(
        "Continue autonomously from your own plan and close the remaining structured gaps.",
        current_stage="stage2_real_dataset_validation",
        next_action="document_hypothesis_faithful_validation",
        state_evidence=state_evidence,
    )

    for text in (artifact_text, continue_text):
        assert "Repair writer contract (stage2_real_dataset_validation):" in text
        assert "stage_evidence.stage2_artifact_validation" in text
        assert "stage_evidence.hypothesis_faithful_validation" in text
        assert "validation_capture: stage_evidence.stage2_artifact_validation" in text
        assert "/workspace/project/results/stage2/run_manifest.json" in text
        assert "/workspace/project/results/stage2/generated/" in text
        assert "dataset_manifest.json, run_manifest.json, and report.md to the experiment-scoped canonical root" in text
        assert "Validator contract:" not in text
        assert "Hypothesis-faithful contract:" not in text


def test_artifact_repair_and_continue_specializers_reuse_shared_host_transition_judgment_line():
    _, _, _, state_evidence = _build_state_evidence_fixture()

    artifact_text = specialize_artifact_request_instruction(
        "Repair the missing structured artifacts and stay on the current stage until the validator-backed contract passes.",
        current_stage="stage2_real_dataset_validation",
        phase_reason="stage2_hypothesis_faithful_validation_gap_detected",
        next_action="document_hypothesis_faithful_validation",
        state_evidence=state_evidence,
    )
    repair_text = specialize_repair_request_instruction(
        "Repair the runtime or artifact issue and continue.",
        current_stage="stage2_real_dataset_validation",
        next_action="document_hypothesis_faithful_validation",
        latest_errors=["validator invocation failed"],
        state_evidence=state_evidence,
    )
    continue_text = specialize_continue_request_instruction(
        "Continue autonomously from your own plan and close the remaining structured gaps.",
        current_stage="stage2_real_dataset_validation",
        next_action="document_hypothesis_faithful_validation",
        state_evidence=state_evidence,
    )

    expected_line = (
        "Host transition gate remains blocked on artifact-contract completeness for "
        "stage2 real dataset validation."
    )
    for text in (artifact_text, repair_text, continue_text):
        assert expected_line in text


def test_stage2_continue_specializer_keeps_focused_run_manifest_contract_even_from_generic_artifact_action():
    state_evidence = {
        "missing_artifacts": ["run_manifest_json", "report_md"],
        "invalid_artifacts": ["dataset_manifest_json"],
        "stage_evidence_signals": {
            "run_manifest_stage_evidence_missing_fields": []
        },
        "follow_up_context": {},
        "risk_flags": [
            "required_artifacts_missing",
            "artifact_validation_failed",
        ],
    }

    continue_text = specialize_continue_request_instruction(
        "Continue autonomously from your own plan and close the remaining structured gaps.",
        current_stage="stage2_real_dataset_validation",
        next_action="generate_missing_stage2_artifacts",
        state_evidence=state_evidence,
    )

    assert "Immediate continue target: close the remaining structured artifact or stage-evidence gaps before any completion claim." in continue_text
    assert "Repair writer contract (stage2_real_dataset_validation):" in continue_text
    assert "Priority files: dataset_manifest_json, run_manifest_json, report_md." in continue_text
    assert "/workspace/project/results/stage2/run_manifest.json" in continue_text
    assert "/workspace/project/results/stage2/generated/" in continue_text
    assert "dataset_manifest.json, run_manifest.json, and report.md to the experiment-scoped canonical root" in continue_text


def test_stage2_continue_specializer_prefers_host_stage_truth_over_generic_next_action():
    state_evidence = {
        "missing_artifacts": ["run_manifest_json", "report_md"],
        "invalid_artifacts": ["dataset_manifest_json"],
        "stage_evidence_signals": {
            "run_manifest_stage_evidence_missing_fields": []
        },
        "follow_up_context": {},
        "stage_consistency": {
            "host_next_recommended_action": "document_hypothesis_faithful_validation",
        },
        "risk_flags": [
            "required_artifacts_missing",
            "artifact_validation_failed",
            "follow_up_stage_contract_retry",
        ],
    }

    continue_text = specialize_continue_request_instruction(
        "Continue autonomously from your own plan and close the remaining structured gaps.",
        current_stage="stage2_real_dataset_validation",
        next_action="continue_current_stage",
        state_evidence=state_evidence,
    )

    assert (
        "Immediate continue target: focus the next autonomous step on "
        "`document_hypothesis_faithful_validation`."
        in continue_text
    )
    assert "stage_evidence.hypothesis_faithful_validation" in continue_text


def test_stage2_specializer_keeps_scoped_paths_when_state_evidence_is_scoped():
    runtime_config = build_stage_runtime_config(
        "stage2_real_dataset_validation",
        artifact_scope_id="exp_scope_demo",
    )
    state_evidence = {
        "missing_artifacts": ["run_manifest_json", "report_md"],
        "invalid_artifacts": ["dataset_manifest_json"],
        "stage_evidence_signals": {
            "run_manifest_stage_evidence_missing_fields": [
                "stage2_artifact_validation",
                "hypothesis_faithful_validation",
            ]
        },
        "follow_up_context": {
            "state_aware_route": "stage_contract_incomplete",
            "recommended_next_action": "document_hypothesis_faithful_validation",
        },
        "risk_flags": [
            "stage_evidence_gap_detected",
            "follow_up_stage_contract_retry",
        ],
        "current_stage_runtime_config": runtime_config,
    }

    artifact_text = specialize_artifact_request_instruction(
        "Repair the scoped Stage 2 artifacts under /workspace/project/results/exp_scope_demo/stage2 and mirror them to /workspace/project/results/exp_scope_demo/.",
        current_stage="stage2_real_dataset_validation",
        phase_reason="stage2_hypothesis_faithful_validation_gap_detected",
        next_action="document_hypothesis_faithful_validation",
        state_evidence=state_evidence,
    )

    assert "/workspace/project/results/exp_scope_demo/stage2/run_manifest.json" in artifact_text
    assert "/workspace/project/results/exp_scope_demo/stage2/generated/" in artifact_text
    assert "/workspace/project/results/exp_scope_demo/run_manifest.json" in artifact_text
    assert "/workspace/project/results/stage2/run_manifest.json" not in artifact_text
    assert "/workspace/project/results/stage2/generated/" not in artifact_text


def test_stage5_run_manifest_contract_lines_are_compact_but_preserve_schema_and_validator_requirements():
    contract_text = "\n".join(
        _build_stage5_run_manifest_contract_lines(
            missing_fields=[
                "ablation_table",
                "component_comparison",
                "controlled_fairness_check",
            ]
        )
    )

    assert len(contract_text) < 2600
    assert "Stage 5 priority override:" in contract_text
    assert (
        "Priority fields: ablation_table, component_comparison, controlled_fairness_check."
        in contract_text
    )
    assert "Repair writer contract (stage5_component_ablation):" in contract_text
    assert "stage_evidence.ablation_table" in contract_text
    assert "stage_evidence.component_comparison" in contract_text
    assert "stage_evidence.controlled_fairness_check" in contract_text
    assert "validation_capture: validation" in contract_text
    assert "same_dataset=true" in contract_text
    assert "same_budget=true" in contract_text
    assert "candidate-pool budget" in contract_text
    assert "consensus_no_gate` versus `single_template_baseline`" in contract_text
    assert "`gated_consensus_full` versus `consensus_no_gate`" in contract_text
    assert "dataset_manifest.json.data_source" in contract_text
    assert "dataset_id, url, version, or citation" in contract_text
    assert "top-level run_manifest.validation" in contract_text
    assert "fix that emitting code before rerun" in contract_text
    assert "/workspace/project/results/stage5/validate_stage5_artifacts.py" in contract_text
    assert "Canonical root mirror contract:" not in contract_text


def test_stage5_compact_contract_lines_cover_exported_stage_evidence_fields():
    contract = build_stage_artifact_validation_contract("stage5_component_ablation")
    contract_text = "\n".join(
        _build_stage5_run_manifest_contract_lines(
            missing_fields=contract["run_manifest_contract"]["stage_evidence_fields"]
        )
    )

    for field_name in contract["run_manifest_contract"]["stage_evidence_fields"]:
        assert field_name in contract_text
    assert "validation_capture: validation" in contract_text


def test_stage5_artifact_and_continue_specializers_reuse_compact_run_manifest_contract():
    state_evidence = {
        "missing_artifacts": ["run_manifest_json"],
        "invalid_artifacts": [],
        "stage_evidence_signals": {
            "run_manifest_stage_evidence_missing_fields": [
                "ablation_table",
                "component_comparison",
                "controlled_fairness_check",
            ]
        },
        "follow_up_context": {
            "state_aware_route": "stage_contract_incomplete",
            "recommended_next_action": "record_controlled_fairness_check",
        },
        "risk_flags": [
            "stage_evidence_gap_detected",
            "follow_up_stage_contract_retry",
        ],
    }

    artifact_text = specialize_artifact_request_instruction(
        "Repair the missing structured artifacts and stay on the current stage until the validator-backed contract passes.",
        current_stage="stage5_component_ablation",
        phase_reason="stage5_controlled_fairness_gap_detected",
        next_action="record_controlled_fairness_check",
        state_evidence=state_evidence,
    )
    continue_text = specialize_continue_request_instruction(
        "Continue autonomously from your own plan and close the remaining structured gaps.",
        current_stage="stage5_component_ablation",
        next_action="record_controlled_fairness_check",
        state_evidence=state_evidence,
    )

    for text in (artifact_text, continue_text):
        assert "Stage 5 priority override:" in text
        assert "Repair writer contract (stage5_component_ablation):" in text
        assert "stage_evidence.controlled_fairness_check" in text
        assert "validation_capture: validation" in text
        assert "same_dataset=true" in text
        assert "same_budget=true" in text
        assert "candidate-pool budget" in text
        assert "consensus_no_gate` versus `single_template_baseline`" in text
        assert "`gated_consensus_full` versus `consensus_no_gate`" in text
        assert "dataset_manifest.json.data_source" in text
        assert "top-level run_manifest.validation" in text
        assert "post-run JSON-only patches" in text
        assert "Canonical root mirror contract:" not in text


def test_stage5_artifact_specializer_prefers_validation_capture_when_phase_gap_is_only_artifact_validation():
    state_evidence = {
        "missing_artifacts": [],
        "invalid_artifacts": [],
        "stage_evidence_signals": {
            "run_manifest_stage_evidence_missing_fields": [],
            "parsed_evidence": {
                "artifact_validation_ready": "False",
                "validator_ready": "False",
                "ablation_table_present": "True",
                "component_comparison_present": "True",
                "controlled_fairness_check_present": "True",
            },
        },
        "follow_up_context": {},
        "risk_flags": [],
    }

    artifact_text = specialize_artifact_request_instruction(
        "Repair the missing structured artifacts and stay on the current stage until the validator-backed contract passes.",
        current_stage="stage5_component_ablation",
        phase_reason="stage5_component_ablation_phase_sequence_missing_artifact_validation",
        next_action="continue_stage5_component_ablation",
        state_evidence=state_evidence,
    )

    assert "Finalize the top-level Stage 5 validation capture" in artifact_text
    assert "validator_status='passed'" in artifact_text
    assert "run_manifest.validation" in artifact_text


def test_stage5_artifact_specializer_prefers_validation_capture_when_run_manifest_is_stale_even_without_parsed_validator_flags():
    state_evidence = {
        "missing_artifacts": [],
        "invalid_artifacts": ["run_manifest_json"],
        "artifact_readiness": {
            "run_manifest_ready": False,
        },
        "stage_evidence_signals": {
            "run_manifest_stage_evidence_ready": True,
            "run_manifest_stage_evidence_missing_fields": [],
            "parsed_evidence": {
                "ablation_table_present": "True",
                "component_comparison_present": "True",
                "controlled_fairness_check_present": "True",
            },
        },
        "follow_up_context": {},
        "risk_flags": ["artifact_validation_failed"],
    }

    artifact_text = specialize_artifact_request_instruction(
        "Repair the missing structured artifacts and stay on the current stage until the validator-backed contract passes.",
        current_stage="stage5_component_ablation",
        phase_reason="stage5_component_ablation_phase_sequence_missing_artifact_validation",
        next_action="continue_stage5_component_ablation",
        state_evidence=state_evidence,
    )

    assert "Finalize the top-level Stage 5 validation capture" in artifact_text
    assert "validator_status='passed'" in artifact_text
    assert "run_manifest.validation" in artifact_text


def test_stage_transition_specializer_no_longer_instructs_agent_to_record_stage_transition_truth():
    text = specialize_stage_transition_instruction(
        "Stage-transition gate is not approved yet for the current stage.",
        current_stage="stage5_component_ablation",
        next_stage="completed",
        next_action="complete_stage5_component_ablation",
        transition_mode="phase_gate_pass",
        state_evidence={},
    )

    assert "Do not add `stage_transition` to STAGE_PHASE_SEQUENCE.json" in text
    assert "Record `stage_transition` only in the current-stage phase truth" not in text
    assert "Immediate focus remains `report_current_stage_transition_evidence_and_wait`" in text


def test_stage_transition_specializer_reuses_shared_host_transition_route_reason_prefix():
    text = specialize_stage_transition_instruction(
        "Stage-transition gate is not approved yet for the current stage.",
        current_stage="stage2_real_dataset_validation",
        next_stage="stage3_systematic_tuning",
        next_action="document_hypothesis_faithful_validation",
        transition_mode="phase_gate_blocked",
        state_evidence={
            "host_transition_gate": {
                "route_reason": "artifact_contract_incomplete",
            },
        },
    )

    assert (
        "Host transition gate remains blocked on artifact-contract completeness for "
        "stage2 real dataset validation."
    ) in text
    assert (
        "Immediate focus stays `document_hypothesis_faithful_validation`"
        in text
    )


def test_stage1_manifest_contract_lines_are_compact_but_preserve_schema_requirements():
    contract_text = "\n".join(_build_stage1_manifest_contract_lines())

    assert len(contract_text) < 1600
    assert "Stage 1 priority override:" in contract_text
    assert "Repair writer contract (stage1_basic_validation):" in contract_text
    assert "stage_name, stage_artifact_dir, mirrored_to_root, canonical_artifact_paths, data_source, is_real_data" in contract_text
    assert "mirrored_to_root=true" in contract_text
    assert "/workspace/project/results/stage1" in contract_text
    assert "source, dataset_name" in contract_text
    assert "directly on data_source" in contract_text
    assert "validation_capture: validation" in contract_text
    assert "code_entrypoints" in contract_text
    assert "Metrics must expose at least one numeric value" in contract_text
    assert "one shell command string per terminal action" in contract_text


def test_stage1_continue_specializer_reuses_compact_manifest_contract():
    state_evidence = {
        "missing_artifacts": [],
        "invalid_artifacts": ["dataset_manifest_json", "run_manifest_json"],
        "follow_up_context": {
            "state_aware_route": "stage_contract_incomplete",
            "recommended_next_action": "obtain_runnable_experiment_signal",
        },
        "risk_flags": [
            "artifact_validation_failed",
            "follow_up_stage_contract_retry",
        ],
    }

    continue_text = specialize_continue_request_instruction(
        "Continue autonomously from your own plan and close the remaining structured gaps.",
        current_stage="stage1_basic_validation",
        next_action="obtain_runnable_experiment_signal",
        state_evidence=state_evidence,
    )
    repair_text = specialize_repair_request_instruction(
        "Repair the runtime or artifact issue and continue.",
        current_stage="stage1_basic_validation",
        next_action="obtain_runnable_experiment_signal",
        latest_errors=["multiple terminal commands were rejected"],
        state_evidence=state_evidence,
    )

    for text in (continue_text, repair_text):
        assert "Stage 1 priority override:" in text
        assert "Repair writer contract (stage1_basic_validation):" in text
        assert "mirrored_to_root=true" in text
        assert "/workspace/project/results/stage1" in text
        assert "source, dataset_name" in text
        assert "directly on data_source" in text
        assert "validation_capture: validation" in text
        assert "code_entrypoints" in text
        assert "Metrics must expose at least one numeric value" in text
        assert "one shell command string per terminal action" in text
