from agents.experiment_execution_input_builder import ExperimentExecutionInputBuilder


def test_execution_input_builder_normalizes_resume_context_to_canonical_follow_up_fields():
    builder = ExperimentExecutionInputBuilder()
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

    package = builder.build_input_package(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage2",
        objective_context={"summary": "Continue host-approved validation."},
        current_stage="stage2_real_dataset_validation",
        artifact_scope_id="exp-1__scope",
        resume_context={
            "resume_requested": True,
            "resume_from": "exp-1",
            "requested_stage": "stage1_basic_validation",
            "sandbox_mode": "reuse",
            "follow_up_intent": "resume_stage_contract_retry",
            "recommended_next_action": "repair_stage_artifacts",
            "state_aware_route": "stage_contract_incomplete",
            "follow_up_context": {
                "requested_stage": "stage2_real_dataset_validation",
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
        },
        follow_up_context={
            "requested_stage": "stage2_real_dataset_validation",
            "recommended_next_action": "continue_stage2_real_dataset_validation",
            "state_aware_route": "stage_contract_incomplete",
            "stage_loop": stage_loop,
            "prior_stage_summary": {
                "current_stage": "stage1_basic_validation",
            },
        },
    )

    assert package["resume_context"] == {
        "resume_requested": True,
        "resume_from": "exp-1",
        "requested_stage": "stage2_real_dataset_validation",
        "carry_over_notes": [],
        "sandbox_mode": "reuse",
        "sandbox_decision_reason": "",
        "follow_up_intent": "resume_stage_contract_retry",
        "recommended_next_action": "continue_stage2_real_dataset_validation",
        "state_aware_route": "stage_contract_incomplete",
        "stage_loop": stage_loop,
    }


def test_execution_input_builder_surfaces_stage_evidence_rows_sidecar_requirement():
    builder = ExperimentExecutionInputBuilder()

    package = builder.build_input_package(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage2",
        objective_context={"summary": "Continue host-approved validation."},
        current_stage="stage2_real_dataset_validation",
        artifact_scope_id="exp-1__scope",
        resume_context={},
        follow_up_context={},
    )

    assert any(
        "evidence_rows sidecar" in requirement
        and "cohort_row, paired_row" in requirement
        and "/results/exp-1__scope/stage2/evidence_rows.json" in requirement
        for requirement in package["requirements"]
    )


def test_execution_input_builder_returns_exact_v1_without_any_v2_shadow_keys():
    builder = ExperimentExecutionInputBuilder()
    package = builder.build_input_package(
        hypothesis="Test hypothesis",
        domain="protein_structure",
        user_goal="Validate stage1",
        objective_context={"summary": "Keep the live input on V1."},
        current_stage="stage1_basic_validation",
        artifact_scope_id="exp-v1__scope",
        resume_context={},
        follow_up_context={},
    )

    def collect_keys(value):
        if isinstance(value, dict):
            keys = set(value)
            for item in value.values():
                keys.update(collect_keys(item))
            return keys
        if isinstance(value, list):
            keys = set()
            for item in value:
                keys.update(collect_keys(item))
            return keys
        return set()

    assert package["schema_version"] == "experiment_spec_v1"
    assert "experiment_spec_v2_shadow" not in collect_keys(package)
    assert "experiment_spec_v2_comparison" not in collect_keys(package)
    assert "domain_context" not in package
    assert "run_local_task_contract" not in package
