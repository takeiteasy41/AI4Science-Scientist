import json
from copy import deepcopy

from agents.experiment_state_controller import (
    ExperimentStateController,
    build_state_controller_prompt_size_summary,
)
from core.experiment_state_controller_payload import (
    build_state_controller_payload,
    build_state_controller_payload_size_summary,
    build_state_controller_prompt_payload,
    build_state_controller_prompt_payload_size_summary,
    build_state_controller_prompt_context,
)
from core.experiment_stage_contracts import (
    build_sandbox_policy_text,
    build_stage_contract_text,
    build_stage_protocol_text,
    build_state_controller_protocol_text,
    build_state_controller_sandbox_policy_text,
    build_state_controller_stage_contract_text,
)
from core.state_evidence import (
    build_state_controller_evidence_summary_text,
    build_state_evidence_summary_text,
)


def test_state_controller_prompt_payload_compacts_bulky_fields_without_mutation():
    payload = build_state_controller_payload(
        intent="request_artifacts",
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "next_action": "generate_missing_stage2_artifacts",
            "stage_status": {
                "stage2_real_dataset_validation": {
                    "status": "in_progress",
                    "evidence": ["artifact_ready=false"],
                }
            },
        },
        artifact_probe={
            "ready": False,
            "missing": ["run_manifest_json"],
            "invalid": [],
            "details": {
                "run_manifest_json": {
                    "present": False,
                    "path": "/workspace/project/results/run_manifest.json",
                }
            },
        },
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        latest_message="Stage 2 artifacts are still missing.",
        latest_errors=["missing run_manifest.json"],
        paper_entry_policy="stage5_only",
        experiment_state_summary={
            "current_stage": "stage2_real_dataset_validation",
            "host_transition_gate": {
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_action": "document_hypothesis_faithful_validation",
                "stage_transition_candidate": False,
                "gate_status": "blocked",
                "route_reason": "artifact_validation_ready",
                "missing_required_phase_records": [
                    "artifact_validation",
                    "stage_transition",
                ],
            },
            "follow_up_experiment_plan": {
                "plan_type": "resume_stage_contract_retry",
                "start_stage": "stage2_real_dataset_validation",
                "recommended_next_action": "document_hypothesis_faithful_validation",
                "state_aware_route": "stage_contract_incomplete",
            },
            "supervision_state": {"current_phase": "artifact_validation"},
        },
    )
    original_payload = deepcopy(payload)

    prompt_payload = build_state_controller_prompt_payload(payload)
    prompt_context = build_state_controller_prompt_context(payload)
    payload_summary = build_state_controller_payload_size_summary(payload)
    prompt_payload_summary = build_state_controller_prompt_payload_size_summary(payload)
    prompt_summary = build_state_controller_prompt_size_summary(payload)

    assert payload == original_payload
    assert prompt_payload.keys() == {
        "intent",
        "dataset_policy",
        "paper_entry_policy",
        "latest_message_excerpt",
        "latest_errors",
        "stage_brief",
        "artifact_brief",
        "host_summary_brief",
        "state_evidence_brief",
    }
    assert "stage_state" not in prompt_payload
    assert "artifact_probe" not in prompt_payload
    assert "experiment_state_summary" not in prompt_payload
    assert "state_evidence" not in prompt_payload
    assert prompt_payload["stage_brief"]["current_stage"] == "stage2_real_dataset_validation"
    assert (
        prompt_payload["artifact_brief"]["artifacts"]["run_manifest_json"]["path_present"]
        is True
    )
    assert (
        prompt_payload["host_summary_brief"]["supervision_state"]["current_phase"]
        == "artifact_validation"
    )
    assert (
        prompt_payload["host_summary_brief"]["host_transition_gate"]["route_reason"]
        == "artifact_validation_ready"
    )
    assert (
        prompt_payload["state_evidence_brief"]["stage_consistency"]["consistency_status"]
        == "snapshot_only"
    )
    assert (
        prompt_payload["state_evidence_brief"]["follow_up_context"]["requested_stage"]
        == "stage2_real_dataset_validation"
    )
    assert (
        prompt_payload["state_evidence_brief"]["host_transition_gate"]["route_reason"]
        == "artifact_validation_ready"
    )
    assert (
        prompt_context["follow_up_specialization_text"]
        == "- requested_stage=stage2_real_dataset_validation; "
        "follow_up_intent=resume_stage_contract_retry; "
        "state_aware_route=stage_contract_incomplete; "
        "recommended_next_action=document_hypothesis_faithful_validation; "
        "host_transition_route_reason=artifact_validation_ready"
    )
    assert payload_summary["section_chars"].keys() == {
        "intent",
        "stage_state",
        "artifact_probe",
        "dataset_policy",
        "paper_entry_policy",
        "latest_message_excerpt",
        "latest_errors",
        "experiment_state_summary",
        "state_evidence",
        "stage_consistency",
        "key_evidence_summary",
    }
    assert prompt_payload_summary["section_chars"].keys() == {
        "intent",
        "dataset_policy",
        "paper_entry_policy",
        "latest_message_excerpt",
        "latest_errors",
        "stage_brief",
        "artifact_brief",
        "host_summary_brief",
        "state_evidence_brief",
    }
    assert payload_summary["payload_json_chars"] >= payload_summary["section_chars"]["stage_state"]
    assert prompt_payload_summary["payload_json_chars"] < payload_summary["payload_json_chars"]
    assert (
        prompt_context["state_evidence_summary_text"]
        == build_state_controller_evidence_summary_text(payload["state_evidence"])
    )
    assert "transition_gate=status:blocked;route:artifact_validation_ready" in (
        prompt_context["state_evidence_summary_text"]
    )
    assert (
        len(prompt_context["state_evidence_summary_text"])
        < len(build_state_evidence_summary_text(payload["state_evidence"]))
    )
    assert "Current stage runtime config" not in prompt_context["state_evidence_summary_text"]
    full_stage_contract = build_stage_contract_text("stage2_real_dataset_validation")
    compact_stage_contract = build_state_controller_stage_contract_text(
        "stage2_real_dataset_validation"
    )
    full_stage_protocol = build_stage_protocol_text()
    compact_stage_protocol = build_state_controller_protocol_text()
    full_sandbox_policy = build_sandbox_policy_text()
    compact_sandbox_policy = build_state_controller_sandbox_policy_text()
    assert len(compact_stage_contract) < len(full_stage_contract)
    assert len(compact_stage_protocol) < len(full_stage_protocol)
    assert len(compact_sandbox_policy) < len(full_sandbox_policy)
    assert "stage=stage2_real_dataset_validation" in compact_stage_contract
    assert "exit_criteria=" in compact_stage_contract
    assert "scientific completion criteria" in compact_stage_protocol
    assert "fresh sandbox" in compact_sandbox_policy
    assert prompt_summary["section_chars"]["stage_contract_text"] == len(
        compact_stage_contract
    )
    assert prompt_summary["section_chars"]["stage_protocol_text"] == len(
        compact_stage_protocol
    )
    assert prompt_summary["section_chars"]["sandbox_policy_text"] == len(
        compact_sandbox_policy
    )
    assert prompt_summary["section_chars"].keys() == {
        "stage_contract_text",
        "state_evidence_summary_text",
        "follow_up_specialization_text",
        "stage_protocol_text",
        "sandbox_policy_text",
        "few_shot_examples",
        "payload_json",
    }
    assert prompt_summary["prompt_chars"] >= prompt_summary["section_chars"]["payload_json"]
    assert prompt_summary["payload_size_summary"] == payload_summary
    assert prompt_summary["prompt_payload_size_summary"] == prompt_payload_summary


def test_state_controller_few_shot_examples_render_compactly_without_losing_cases():
    examples = ExperimentStateController._get_few_shot_examples()
    few_shot = ExperimentStateController._build_few_shot_examples()
    legacy_render = "\n".join(
        line
        for idx, example in enumerate(examples, 1)
        for line in (
            f"Example {idx}: {example['when']}",
            (
                "host_transition_route_reason: "
                + str(example.get("host_transition_route_reason", "") or "none")
            ),
            json.dumps(example["decision"], ensure_ascii=False, indent=2),
        )
    )

    assert len(examples) == 8
    assert len(few_shot) < len(legacy_render)
    assert few_shot.count("Example ") == len(examples)
    assert 'decision={"decision_type":"request_artifacts"' in few_shot
    assert "host_transition_route_reason=" in few_shot
    assert "host_transition_route_reason=stage_transition_candidate" in few_shot
    assert "\n{" not in few_shot
    stage1_transition = next(
        example
        for example in examples
        if example["when"] == "stage1_transition_ready"
    )
    assert (
        stage1_transition["host_transition_route_reason"]
        == "stage_transition_candidate"
    )
    assert (
        stage1_transition["decision"]["next_action"]
        == "complete_stage1_basic_validation"
    )


def test_state_controller_prompt_payload_preserves_findings_verdict_separately():
    payload = build_state_controller_payload(
        intent="continue",
        stage_state={
            "current_stage": "stage3_systematic_tuning",
            "next_action": "continue_stage3_systematic_tuning",
        },
        artifact_probe={"ready": True, "missing": [], "invalid": []},
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        latest_message="Host summary is available.",
        latest_errors=[],
        experiment_state_summary={},
        state_evidence={
            "implementation_review": {
                "findings_verdict": "revise",
                "verdict": "revise",
                "gate_status": "exhausted",
                "summary": "Reviewer findings remain as non-blocking evidence.",
                "review_attempt": 2,
                "max_rounds": 2,
                "round_limit_reached": True,
            }
        },
    )

    prompt_payload = build_state_controller_prompt_payload(payload)
    implementation_review = prompt_payload["state_evidence_brief"][
        "implementation_review"
    ]

    assert implementation_review["findings_verdict"] == "revise"
    assert implementation_review["verdict"] == "revise"
    assert implementation_review["gate_status"] == "exhausted"


def test_state_controller_compaction_keeps_fallback_decision_semantics(monkeypatch):
    controller = ExperimentStateController()
    monkeypatch.setattr(controller.llm, "chat", lambda **kwargs: "")

    decision = controller.build_decision(
        intent="request_artifacts",
        stage_state={
            "current_stage": "stage2_real_dataset_validation",
            "next_action": "generate_missing_stage2_artifacts",
            "candidate_next_stage": "stage2_real_dataset_validation",
            "current_stage_exit_ready": False,
            "stage_transition_candidate": False,
            "completed_stages": ["stage1_basic_validation"],
            "stage_status": {
                "stage2_real_dataset_validation": {
                    "status": "in_progress",
                    "evidence": [
                        "artifact_validation_ready=false",
                        "run_manifest_stage_evidence_ready=false",
                    ],
                }
            },
        },
        artifact_probe={
            "ready": False,
            "missing": ["run_manifest_json"],
            "invalid": [],
        },
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        latest_message="run_manifest.json is still missing",
        latest_errors=[],
        fallback_text="Finish Stage 2 by writing the missing run_manifest.json artifact.",
        paper_entry_policy="stage5_only",
        experiment_state_summary={
            "current_stage": "stage2_real_dataset_validation",
            "current_stage_exit_ready": False,
            "candidate_next_stage": "stage2_real_dataset_validation",
            "host_transition_gate": {
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage2_real_dataset_validation",
                "next_action": "generate_missing_stage2_artifacts",
                "stage_transition_candidate": False,
                "gate_status": "blocked",
                "route_reason": "artifact_validation_ready",
            },
            "supervision_state": {
                "current_phase": "artifact_validation",
                "current_round": 2,
            },
        },
    )

    assert decision["source"] == "state_controller_instruction"
    assert decision["decision_type"] == "request_artifacts"
    assert decision["current_stage"] == "stage2_real_dataset_validation"
    assert decision["next_stage"] == "stage2_real_dataset_validation"
    assert decision["next_action"] == "generate_missing_stage2_artifacts"
    assert decision["allow_stage_exit"] is False
    assert (
        "Host transition gate remains blocked on artifact validation"
        in decision["instruction"]
    )
    assert "Immediate focus remains `generate_missing_stage2_artifacts`." in decision[
        "instruction"
    ]
    assert "missing run_manifest.json artifact" in decision["instruction"]
