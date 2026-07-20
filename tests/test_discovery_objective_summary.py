from agents.experiment_coordinator import ExperimentCoordinator
from core.stage_io_schema import validate_stage_payload
from workflows.discovery_loop import DiscoveryWorkflow


def _build_workflow_stub():
    workflow = object.__new__(DiscoveryWorkflow)
    workflow._assess_paper_readiness = lambda **kwargs: {
        "ready": False,
        "blocking_issues": ["artifact_status_not_schema_valid:invalid"],
    }
    return workflow


def test_summarize_final_objective_status_prioritizes_technical_failure_over_unmet_objective():
    workflow = _build_workflow_stub()

    summary = workflow._summarize_final_objective_status(
        {
            "stages": {
                "execution": {
                    "status": "failed_validation",
                    "runtime_status": "incomplete",
                    "artifact_status": "invalid",
                    "metric_status": "valid",
                    "stage_snapshot": {
                        "current_stage": "stage5_component_ablation",
                    },
                },
                "analysis": {
                    "objective_assessment": {
                        "status": "unmet",
                        "reason": "analysis_signal_insufficient",
                        "blocking_issues": ["technical_execution_not_valid"],
                    }
                },
                "parameter_tuning": {},
            },
            "experiment_objective": {
                "summary": "Obtain stable, interpretable experimental signals.",
                "objective_type": "analyze_behavior",
            },
            "failure_packet": {
                "failure_type": "artifact_validation_failure",
                "next_action": "finalize_stage5_validation_capture",
            },
        }
    )

    assert summary["final_objective_status"] == "technical_failure"
    assert summary["gate_decision"] == "structured_failure"
    assert summary["state_aware_route"] == "artifact_validation_failure"
    assert summary["execution_status"] == "failed_validation"
    assert summary["artifact_status"] == "invalid"


def test_summarize_final_objective_status_prefers_stage_snapshot_next_action_for_stage_contract_retry():
    workflow = _build_workflow_stub()

    summary = workflow._summarize_final_objective_status(
        {
            "stages": {
                "execution": {
                    "status": "completed",
                    "runtime_status": "completed",
                    "artifact_status": "schema_valid",
                    "metric_status": "valid",
                    "stage_snapshot": {
                        "current_stage": "stage1_basic_validation",
                        "next_action": "complete_stage1_basic_validation",
                        "stage_transition_candidate": True,
                        "candidate_next_stage": "stage2_real_dataset_validation",
                    },
                },
                "analysis": {
                    "objective_assessment": {
                        "status": "unmet",
                        "reason": "stage_contract_not_complete",
                        "blocking_issues": ["real_dataset_stage_not_reached"],
                    }
                },
                "parameter_tuning": {},
            },
            "experiment_state": {
                "next_recommended_action": "complete_stage1_basic_validation",
            },
            "experiment_objective": {
                "summary": "Complete the supervised Stage 1 contract.",
                "objective_type": "analyze_behavior",
            },
            "failure_packet": {
                "failure_type": "stage_contract_incomplete",
            },
        }
    )

    assert summary["state_aware_route"] == "stage_contract_incomplete"
    assert summary["requires_stage_contract_completion"] is True
    assert summary["recommended_next_action"] == "complete_stage1_basic_validation"


def test_summarize_final_objective_status_uses_host_transition_gate_when_failure_packet_is_empty():
    workflow = _build_workflow_stub()

    summary = workflow._summarize_final_objective_status(
        {
            "stages": {
                "execution": {
                    "status": "completed",
                    "runtime_status": "completed",
                    "artifact_status": "schema_valid",
                    "metric_status": "validated",
                    "host_transition_gate": {
                        "current_stage": "stage2_real_dataset_validation",
                        "candidate_next_stage": "stage3_systematic_tuning",
                        "next_action": "revise_hypothesis_faithful_implementation",
                        "stage_transition_candidate": False,
                        "gate_status": "blocked",
                    },
                    "stage_snapshot": {
                        "current_stage": "stage2_real_dataset_validation",
                        "next_action": "revise_hypothesis_faithful_implementation",
                        "stage_transition_candidate": False,
                        "candidate_next_stage": "stage3_systematic_tuning",
                    },
                },
                "analysis": {},
                "parameter_tuning": {},
            },
            "experiment_objective": {
                "summary": "Complete the supervised stage contract.",
                "objective_type": "analyze_behavior",
            },
            "failure_packet": {},
        }
    )

    assert summary["state_aware_route"] == "stage_contract_incomplete"
    assert summary["requires_stage_contract_completion"] is True
    assert summary["recommended_next_action"] == "revise_hypothesis_faithful_implementation"


def test_build_codex_stage_loop_policy_only_enables_host_auto_transition_for_codex_backend():
    class _CoordinatorStub:
        def __init__(self, effective_backend: str) -> None:
            self.backend_resolution = {"effective_backend": effective_backend}

    assert DiscoveryWorkflow._build_codex_stage_loop_policy(
        _CoordinatorStub("codex")
    ) == {
        "codex_stage_loop_mode": "host_auto_transition",
    }
    assert (
        DiscoveryWorkflow._build_codex_stage_loop_policy(
            _CoordinatorStub("legacy_backend_debug")
        )
        == {}
    )


def test_resolve_experiment_runtime_label_uses_effective_backend_name():
    class _CoordinatorStub:
        def __init__(self, effective_backend: str) -> None:
            self.backend_resolution = {"effective_backend": effective_backend}

    assert (
        DiscoveryWorkflow._resolve_experiment_runtime_label(
            _CoordinatorStub("codex")
        )
        == "Codex"
    )
    assert (
        DiscoveryWorkflow._resolve_experiment_runtime_label(
            _CoordinatorStub("legacy_backend_debug")
        )
        == "Experiment"
    )
    assert (
        DiscoveryWorkflow._resolve_experiment_runtime_label(
            _CoordinatorStub("injected")
        )
        == "Experiment"
    )


def test_publication_view_marks_technical_failure_as_structured_failure_not_failure_summary():
    coordinator = object.__new__(ExperimentCoordinator)

    publication_view = coordinator.build_discovery_publication_view(
        experiment_results={},
        final_objective_summary={
            "final_objective_status": "technical_failure",
            "gate_decision": "structured_failure",
            "paper_readiness": {
                "ready": False,
                "blocking_issues": ["artifact_status_not_schema_valid:invalid"],
            },
            "recommended_next_action": "finalize_stage5_validation_capture",
            "state_aware_route": "artifact_validation_failure",
            "requires_stage_contract_completion": False,
        },
    )

    assert publication_view["final_objective_status"] == "technical_failure"
    assert publication_view["gate_decision"] == "structured_failure"
    assert publication_view["requires_failure_summary"] is False
    assert publication_view["status_code"] == "TECHNICAL_FAILURE"


def test_publication_view_falls_back_to_stage_snapshot_next_action_when_summary_action_missing():
    coordinator = object.__new__(ExperimentCoordinator)

    publication_view = coordinator.build_discovery_publication_view(
        experiment_results={
            "stage_snapshot": {
                "current_stage": "stage1_basic_validation",
                "next_action": "complete_stage1_basic_validation",
            },
            "experiment_state": {
                "next_recommended_action": "complete_stage1_basic_validation",
            },
        },
        final_objective_summary={
            "final_objective_status": "unmet",
            "gate_decision": "failure_summary",
            "paper_readiness": {
                "ready": False,
                "blocking_issues": [],
            },
            "recommended_next_action": "",
            "state_aware_route": "stage_contract_incomplete",
            "requires_stage_contract_completion": True,
        },
    )

    assert publication_view["recommended_next_action"] == "complete_stage1_basic_validation"
    assert publication_view["requires_stage_contract_retry"] is True


def test_publication_view_prefers_host_stage_truth_over_stale_summary_action():
    coordinator = object.__new__(ExperimentCoordinator)

    publication_view = coordinator.build_discovery_publication_view(
        experiment_results={
            "stage_snapshot": {
                "current_stage": "stage2_real_dataset_validation",
                "candidate_next_stage": "stage3_systematic_tuning",
                "next_action": "complete_stage2_real_dataset_validation",
            },
            "experiment_state": {
                "current_stage": "stage2_real_dataset_validation",
                "next_recommended_action": "complete_stage2_real_dataset_validation",
            },
            "stage_loop": {
                "mode": "host_auto_transition",
                "history": [
                    {
                        "current_stage": "stage2_real_dataset_validation",
                        "host_next_action": "complete_stage2_real_dataset_validation",
                    }
                ],
            },
        },
        final_objective_summary={
            "final_objective_status": "unmet",
            "gate_decision": "failure_summary",
            "paper_readiness": {
                "ready": False,
                "blocking_issues": [],
            },
            "recommended_next_action": "repair_stage_artifacts",
            "state_aware_route": "stage_contract_incomplete",
            "requires_stage_contract_completion": True,
        },
    )

    assert (
        publication_view["recommended_next_action"]
        == "complete_stage2_real_dataset_validation"
    )
    assert publication_view["current_stage"] == "stage2_real_dataset_validation"


def test_publication_view_exposes_paper_gate_mode_and_ignored_blockers():
    coordinator = object.__new__(ExperimentCoordinator)

    publication_view = coordinator.build_discovery_publication_view(
        experiment_results={},
        final_objective_summary={
            "final_objective_status": "satisfied",
            "gate_decision": "allow_paper",
            "paper_readiness": {
                "ready": True,
                "paper_gate_mode": "loose",
                "blocking_issues": [],
                "ignored_blocking_issues": [
                    "supervisor_has_not_allowed_paper_entry"
                ],
            },
            "recommended_next_action": "proceed_to_paper_generation",
            "state_aware_route": "generic_objective_route",
            "requires_stage_contract_completion": False,
        },
    )

    assert publication_view["allow_paper"] is True
    assert publication_view["paper_gate_mode"] == "loose"
    assert publication_view["paper_gate_ignored_blockers"] == [
        "supervisor_has_not_allowed_paper_entry"
    ]


def test_publication_view_carries_stage_loop_summary():
    coordinator = object.__new__(ExperimentCoordinator)

    publication_view = coordinator.build_discovery_publication_view(
        experiment_results={
            "stage_loop": {
                "mode": "host_auto_transition",
                "history": [
                    {"current_stage": "stage1_basic_validation"},
                    {"current_stage": "stage2_real_dataset_validation"},
                ],
                "terminal_stage_ready": True,
                "stop_reason": "terminal_stage_ready_for_completed_packaging",
            }
        },
        final_objective_summary={
            "final_objective_status": "unmet",
            "gate_decision": "failure_summary",
            "paper_readiness": {"ready": False, "blocking_issues": []},
            "recommended_next_action": "complete_stage5_component_ablation",
            "state_aware_route": "stage_contract_incomplete",
            "requires_stage_contract_completion": True,
        },
    )

    assert publication_view["stage_loop"]["mode"] == "host_auto_transition"
    assert publication_view["terminal_stage_ready"] is True
    assert (
        publication_view["stage_loop"]["stop_reason"]
        == "terminal_stage_ready_for_completed_packaging"
    )


def test_publication_view_falls_back_to_stage_loop_history_when_stage_views_are_missing():
    coordinator = object.__new__(ExperimentCoordinator)

    publication_view = coordinator.build_discovery_publication_view(
        experiment_results={
            "stage_loop": {
                "mode": "host_auto_transition",
                "history": [
                    {
                        "current_stage": "stage1_basic_validation",
                        "host_next_action": "complete_stage1_basic_validation",
                    },
                    {
                        "current_stage": "stage2_real_dataset_validation",
                        "host_next_action": "complete_stage2_real_dataset_validation",
                    },
                ],
                "terminal_stage_ready": False,
                "stop_reason": "transition_candidate_not_ready",
            }
        },
        final_objective_summary={
            "final_objective_status": "unmet",
            "gate_decision": "failure_summary",
            "paper_readiness": {"ready": False, "blocking_issues": []},
            "recommended_next_action": "",
            "state_aware_route": "stage_contract_incomplete",
            "requires_stage_contract_completion": True,
        },
    )

    assert publication_view["current_stage"] == "stage2_real_dataset_validation"
    assert (
        publication_view["recommended_next_action"]
        == "complete_stage2_real_dataset_validation"
    )
    assert publication_view["requires_stage_contract_retry"] is True


def test_publication_view_and_checkpoint_payload_propagate_final_closure():
    coordinator = object.__new__(ExperimentCoordinator)
    experiment_results = {
        "final_closure": {
            "schema_version": "paper_ready_final_closure_v1",
            "paper_facing_final_hypothesis": {
                "text": "Reconciled final hypothesis."
            },
        },
        "stage_loop": {
            "mode": "host_auto_transition",
            "history": [{"current_stage": "stage5_component_ablation"}],
            "terminal_stage_ready": True,
            "stop_reason": "terminal_stage_ready_for_completed_packaging",
        },
        "stages": {
            "execution": {
                "status": "completed",
                "artifacts": {},
            }
        },
    }

    publication_view = coordinator.build_discovery_publication_view(
        experiment_results=experiment_results,
        final_objective_summary={
            "final_objective_status": "satisfied",
            "gate_decision": "allow_paper",
            "paper_readiness": {"ready": True},
            "recommended_next_action": "proceed_to_paper_generation",
            "state_aware_route": "generic_objective_route",
            "requires_stage_contract_completion": False,
        },
    )
    assert (
        publication_view["final_closure"]["schema_version"]
        == "paper_ready_final_closure_v1"
    )

    checkpoint_payload = ExperimentCoordinator.build_experiment_checkpoint_payload(
        user_goal="goal",
        goal="goal",
        hypothesis="hypothesis",
        experiment_id="exp-1",
        domain="protein_structure",
        experiment_results=experiment_results,
        final_objective_summary={},
    )
    assert (
        checkpoint_payload["final_closure"]["paper_facing_final_hypothesis"]["text"]
        == "Reconciled final hypothesis."
    )
    assert checkpoint_payload["stage_loop"]["terminal_stage_ready"] is True


def test_summarize_final_objective_status_treats_validated_metric_alias_as_technically_ready():
    workflow = object.__new__(DiscoveryWorkflow)
    observed_stage_snapshots = []

    def _fake_assess_paper_readiness(**kwargs):
        observed_stage_snapshots.append(dict(kwargs.get("stage_snapshot") or {}))
        return {
            "ready": False,
            "blocking_issues": ["stage2_real_dataset_validation_not_completed"],
            "ignored_blocking_issues": [],
            "paper_gate_mode": "loose",
        }

    workflow._assess_paper_readiness = _fake_assess_paper_readiness

    summary = workflow._summarize_final_objective_status(
        {
            "stage_snapshot": {
                "current_stage": "stage5_component_ablation",
                "next_action": "return_structured_experiment_result",
            },
            "stages": {
                "execution": {
                    "status": "completed",
                    "runtime_status": "completed",
                    "artifact_status": "schema_valid",
                    "metric_status": "validated",
                    "stage_snapshot": {
                        "current_stage": "stage1_basic_validation",
                        "next_action": "stale_execution_snapshot",
                    },
                },
                "analysis": {},
                "parameter_tuning": {},
            },
            "experiment_objective": {
                "summary": "Obtain stable, interpretable experimental signals.",
                "objective_type": "analyze_behavior",
            },
            "failure_packet": {},
        }
    )

    assert summary["final_objective_status"] == "unmet"
    assert summary["gate_decision"] == "failure_summary"
    assert summary["metric_status"] == "valid"
    assert observed_stage_snapshots[0]["next_action"] == "return_structured_experiment_result"


def test_summarize_final_objective_status_allows_paper_for_ready_analyze_behavior_runs():
    workflow = object.__new__(DiscoveryWorkflow)
    workflow._assess_paper_readiness = lambda **kwargs: {
        "ready": True,
        "blocking_issues": [],
        "ignored_blocking_issues": ["analysis_stage_not_completed:pending"],
        "paper_gate_mode": "loose",
    }

    summary = workflow._summarize_final_objective_status(
        {
            "stage_snapshot": {
                "current_stage": "stage5_component_ablation",
                "next_action": "return_structured_experiment_result",
            },
            "stages": {
                "execution": {
                    "status": "completed",
                    "runtime_status": "completed",
                    "artifact_status": "schema_valid",
                    "metric_status": "validated",
                },
                "analysis": {
                    "status": "pending",
                },
                "parameter_tuning": {},
            },
            "experiment_objective": {
                "summary": "Obtain stable, interpretable experimental signals.",
                "objective_type": "analyze_behavior",
            },
            "failure_packet": {},
        }
    )

    assert summary["final_objective_status"] == "satisfied"
    assert summary["gate_decision"] == "allow_paper"
    assert summary["recommended_next_action"] == "proceed_to_paper_generation"


def test_validate_paper_stage_payload_accepts_multimodal_only_checkpoint_fields():
    is_valid, payload, errors = validate_stage_payload(
        "paper",
        {
            "user_goal": "goal",
            "goal": "goal",
            "hypothesis": "hypothesis",
            "paper_pipeline_mode": "multimodal_only",
            "paper_path": "results/paper_multimodal/final_paper_package/paper.md",
            "multimodal_project_dir": "results/paper_multimodal/final_paper_package",
            "multimodal_pdf_path": "results/paper_multimodal/final_paper_package/final_paper_package.pdf",
            "multimodal_status_path": "results/paper_multimodal/final_paper_package/multimodal_pdf_status.json",
            "multimodal_manifest_path": "results/paper_multimodal/final_paper_package/multimodal_project_manifest.json",
            "multimodal_final_closure_json": "results/paper_multimodal/final_paper_package/final_closure.json",
            "multimodal_experiment_materials_handoff_json": "results/paper_multimodal/final_paper_package/experiment_materials_handoff.json",
            "multimodal_writeup_inputs_manifest_json": "results/paper_multimodal/final_paper_package/writeup_inputs/manifest.json",
            "paper_source_mode": "seed_from_context",
        },
    )

    assert is_valid
    assert not errors
    assert payload["paper_pipeline_mode"] == "multimodal_only"
    assert payload["paper_path"].endswith("paper.md")
    assert payload["paper_source_mode"] == "seed_from_context"
