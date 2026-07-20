import pytest
from pydantic import ValidationError

from core.artifact_validator import (
    _review_facets_not_blocked,
    build_stage_artifact_validation_contract,
)
from core.experiment_schema import ExperimentSpec, normalize_experiment_spec_payload
from core.experiment_spec import (
    ExperimentSpecVersionError,
    build_experiment_spec,
    normalize_experiment_spec,
)
from core.experiment_stage_contracts import EXPERIMENT_STAGE_ORDER
from core.experiment_validation_design import (
    build_review_facets,
    build_validation_design_review,
    normalize_runtime_fingerprint,
    summarize_validation_design_review,
)
from core.experiment_validator_texts import (
    build_stage2_validator_instruction,
    build_stage_validator_script_text,
)
from core.experiment_writer_contracts import (
    EXPERIMENT_WRITER_CONTRACT_VERSION,
    build_stage_writer_contract,
    render_stage_writer_contract,
    render_stage_writer_contract_from_payload,
)
from core.stage_runtime_config import build_stage_runtime_config


def test_every_stage_runtime_config_exposes_writer_contract():
    for stage_name in EXPERIMENT_STAGE_ORDER:
        runtime_config = build_stage_runtime_config(
            stage_name,
            artifact_scope_id="demo_scope",
        )
        writer_contract = runtime_config["writer_contract"]

        assert writer_contract["contract_version"] == EXPERIMENT_WRITER_CONTRACT_VERSION
        assert writer_contract["stage"] == stage_name
        assert writer_contract["artifact_scope_id"] == "demo_scope"


def test_stage_runtime_config_exposes_validation_design_and_runtime_fingerprint_contracts():
    runtime_config = build_stage_runtime_config(
        "stage1_basic_validation",
        artifact_scope_id="demo_scope",
    )

    validation_design_contract = runtime_config["validation_design_contract"]
    runtime_fingerprint_contract = runtime_config["runtime_fingerprint_contract"]
    artifact_schema = runtime_config["artifact_schema"]
    writer_contract = runtime_config["writer_contract"]

    assert validation_design_contract["schema_version"] == "validation_design_contract_v1"
    assert validation_design_contract["host_owned"] is True
    assert "claimability_rules" in validation_design_contract["required_sections"]
    assert runtime_fingerprint_contract["schema_version"] == "runtime_fingerprint_contract_v1"
    assert runtime_fingerprint_contract["source_of_truth_field"] == "host_observed"
    assert runtime_fingerprint_contract["executor_reported_optional_fields"] == [
        "entrypoint",
        "command_line",
        "model_class",
        "checkpoint_id",
        "resource_degradations_used",
        "resource_degradation_notes",
    ]
    assert runtime_fingerprint_contract["runtime_fingerprint_path"].endswith(
        "/results/demo_scope/stage1/runtime_fingerprint.json"
    )
    assert artifact_schema["evidence_rows_path"].endswith(
        "/results/demo_scope/stage1/evidence_rows.json"
    )
    assert artifact_schema["evidence_rows_required_row_types"] == [
        "trial_row",
        "parameter_row",
        "limitation_row",
    ]
    assert writer_contract["evidence_rows_contract"]["stage_row_types"] == [
        "trial_row",
        "parameter_row",
        "limitation_row",
    ]


def test_stage_runtime_config_artifact_schema_stage_evidence_fields_track_validator_export():
    for stage_name in EXPERIMENT_STAGE_ORDER:
        runtime_config = build_stage_runtime_config(
            stage_name,
            artifact_scope_id="demo_scope",
        )
        validator_contract = build_stage_artifact_validation_contract(stage_name)

        assert runtime_config["artifact_schema"]["stage_evidence_fields"] == (
            validator_contract["run_manifest_contract"]["stage_evidence_fields"]
        )


def test_stage1_writer_contract_explicitly_tracks_summary_level_validation_capture():
    contract = build_stage_writer_contract(
        "stage1_basic_validation",
        artifact_scope_id="demo_scope",
    )

    validation_capture = contract["run_manifest_contract"]["validation_capture"]

    assert validation_capture["location"] == "validation"
    assert validation_capture["writer_location"] == "validation"
    assert validation_capture["required_fields"] == [
        "validator_script",
        "validation_report_path",
        "validator_status",
        "validator_exit_code",
    ]
    assert validation_capture["enforced_by"] == "artifact_validation_summary"
    assert (
        validation_capture["validator_script_path"]
        == "/workspace/project/results/demo_scope/stage1/validate_stage1_artifacts.py"
    )
    assert (
        validation_capture["validation_report_path"]
        == "/workspace/project/results/demo_scope/stage1/stage1_validation_report.json"
    )


def test_stage2_writer_contract_keeps_nested_validation_capture_and_flat_stage_evidence():
    contract = build_stage_writer_contract("stage2_real_dataset_validation")
    run_manifest_contract = contract["run_manifest_contract"]
    validation_capture = run_manifest_contract["validation_capture"]
    field_contracts = run_manifest_contract["evidence_field_contracts"]

    assert run_manifest_contract["stage_evidence_fields"] == [
        "stage2_artifact_validation",
        "hypothesis_faithful_validation",
    ]
    assert validation_capture["location"] == "stage_evidence.stage2_artifact_validation"
    assert validation_capture["validator_read_locations"] == [
        "stage_evidence.stage2_artifact_validation",
    ]
    assert (
        field_contracts["hypothesis_faithful_validation"]["location"]
        == "stage_evidence.hypothesis_faithful_validation"
    )
    assert contract["artifact_schema"]["evidence_rows_path"].endswith(
        "/results/stage2/evidence_rows.json"
    )
    assert contract["evidence_rows_contract"]["stage_row_types"] == [
        "cohort_row",
        "paired_row",
    ]


def test_stage3_to_stage5_writer_contracts_keep_top_level_validation_capture():
    expected = {
        "stage3_systematic_tuning": "baseline_comparison",
        "stage4_research_exploration": "novelty_note",
        "stage5_component_ablation": "controlled_fairness_check",
    }

    for stage_name, focus_field in expected.items():
        contract = build_stage_writer_contract(stage_name)
        run_manifest_contract = contract["run_manifest_contract"]

        assert run_manifest_contract["validation_capture"]["location"] == "validation"
        assert focus_field in run_manifest_contract["stage_evidence_fields"]


def test_writer_contract_is_an_adapter_over_validator_exported_contract_data():
    stage_name = "stage2_real_dataset_validation"
    validator_contract = build_stage_artifact_validation_contract(stage_name)
    writer_contract = build_stage_writer_contract(stage_name)

    assert (
        writer_contract["dataset_manifest_contract"]
        == validator_contract["dataset_manifest_contract"]
    )
    assert (
        writer_contract["run_manifest_contract"]["stage_evidence_fields"]
        == validator_contract["run_manifest_contract"]["stage_evidence_fields"]
    )


def test_writer_contract_renderer_supports_kickoff_transition_and_repair_modes():
    payload = build_stage_writer_contract(
        "stage2_real_dataset_validation",
        artifact_scope_id="demo_scope",
    )

    kickoff = render_stage_writer_contract_from_payload(
        payload,
        mode="kickoff",
        compact=True,
    )
    transition = render_stage_writer_contract(
        "stage3_systematic_tuning",
        mode="transition",
        compact=True,
    )
    repair = render_stage_writer_contract_from_payload(
        payload,
        mode="repair",
        focus_fields=["hypothesis_faithful_validation"],
        compact=True,
    )

    assert "Writer contract (stage2_real_dataset_validation):" in kickoff
    assert "Next-stage writer contract (stage3_systematic_tuning):" in transition
    assert "Repair writer contract (stage2_real_dataset_validation):" in repair
    assert "evidence_rows_path:" in kickoff
    assert "cohort_row, paired_row" in kickoff


def test_stage2_validator_instruction_example_payload_includes_final_status_and_stage_evidence_contract():
    instruction = build_stage2_validator_instruction(
        compact=True,
        artifact_scope_id="demo_scope",
    )

    assert '"final_status": "executed_real_dataset_validation"' in instruction
    assert '"stage_name": "stage2_real_dataset_validation"' in instruction
    assert '"stage_evidence"' in instruction
    assert '"stage2_artifact_validation"' in instruction
    assert '"hypothesis_faithful_validation"' in instruction


def test_stage1_validator_script_text_is_self_contained_and_uses_canonical_paths():
    script = build_stage_validator_script_text(
        "stage1_basic_validation",
        artifact_scope_id="demo_scope",
    )

    assert "from core.artifact_validator import" not in script
    assert 'STAGE_NAME = "stage1_basic_validation"' in script
    assert 'EXPECTED_VALIDATOR_SCRIPT = "/workspace/project/results/demo_scope/stage1/validate_stage1_artifacts.py"' in script
    assert 'DEFAULT_VALIDATION_REPORT_PATH = "/workspace/project/results/demo_scope/stage1/stage1_validation_report.json"' in script
    assert 'run_manifest_validator_status_not_passed' in script
    assert "data_source_provenance_missing" in script


def test_experiment_spec_build_and_normalize_keep_writer_contract_available():
    built = build_experiment_spec(
        hypothesis="demo hypothesis",
        domain="protein_structure",
        user_goal="demo goal",
        current_stage="stage1_basic_validation",
        requirements=[],
        constraints=[],
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        gpu_mode="off",
        artifact_scope_id="demo_scope",
    )

    assert (
        built["stage_runtime_configs"]["stage1_basic_validation"]["writer_contract"]["stage"]
        == "stage1_basic_validation"
    )

    normalized = normalize_experiment_spec(
        {
            "hypothesis": "demo hypothesis",
            "domain": "protein_structure",
            "user_goal": "demo goal",
            "current_stage": "stage1_basic_validation",
            "dataset_policy": "ai4s_datasets_then_hf_then_openml_then_uci",
            "gpu_mode": "off",
            "artifact_scope_id": "demo_scope",
            "stage_runtime_configs": {
                "stage1_basic_validation": {
                    "stage": "stage1_basic_validation",
                }
            },
        }
    )

    assert (
        normalized["stage_runtime_configs"]["stage2_real_dataset_validation"]["writer_contract"]["stage"]
        == "stage2_real_dataset_validation"
    )


def test_experiment_spec_v1_exact_field_set_remains_unchanged():
    built = build_experiment_spec(
        hypothesis="demo hypothesis",
        domain="protein_structure",
        user_goal="demo goal",
        current_stage="stage1_basic_validation",
        requirements=[],
        constraints=[],
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        gpu_mode="off",
    )

    assert set(ExperimentSpec.model_fields) == {
        "schema_version",
        "hypothesis",
        "domain",
        "user_goal",
        "current_stage",
        "artifact_scope_id",
        "resume_context",
        "requirements",
        "constraints",
        "dataset_policy",
        "gpu_mode",
        "sandbox_policy",
        "expected_artifacts",
        "stage_contracts",
        "stage_runtime_configs",
        "artifact_contract_version",
        "paper_entry_policy",
    }
    assert set(built) == set(ExperimentSpec.model_fields)
    assert built["schema_version"] == "experiment_spec_v1"


def test_experiment_spec_v1_model_rejects_explicit_v2_schema_version():
    built = build_experiment_spec(
        hypothesis="demo hypothesis",
        domain="protein_structure",
        user_goal="demo goal",
        current_stage="stage1_basic_validation",
        requirements=[],
        constraints=[],
        dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
        gpu_mode="off",
    )
    built["schema_version"] = "experiment_spec_v2"

    with pytest.raises(ValidationError):
        normalize_experiment_spec_payload(built)


@pytest.mark.parametrize(
    "schema_version",
    ["experiment_spec_v2", "unknown_spec", "", None, 2],
)
def test_experiment_spec_v1_normalizer_rejects_explicit_non_v1_before_field_loss(
    schema_version,
):
    with pytest.raises(ExperimentSpecVersionError):
        normalize_experiment_spec(
            {
                "schema_version": schema_version,
                "hypothesis": "demo hypothesis",
                "domain": "protein_structure",
                "run_local_task_contract": {"must_not_be_silently_dropped": True},
            }
        )


def test_experiment_spec_v1_normalizer_still_accepts_missing_version_legacy_payload():
    normalized = normalize_experiment_spec(
        {
            "hypothesis": "demo hypothesis",
            "domain": "protein_structure",
            "user_goal": "demo goal",
        }
    )

    assert normalized["schema_version"] == "experiment_spec_v1"
    assert normalized["hypothesis"] == "demo hypothesis"
    assert normalized["domain"] == "protein_structure"


def test_runtime_fingerprint_host_observed_keeps_executor_only_identity_fields_outside_host_truth():
    fingerprint = normalize_runtime_fingerprint(
        current_stage="stage1_basic_validation",
        artifact_scope_id="demo_scope",
        candidate_payload={
            "executor_reported": {
                "entrypoint": "/workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py",
                "command_line": "python run_stage1_experiment.py",
                "model_class": "ExecutorOnlyModel",
                "checkpoint_id": "ckpt-demo",
                "imported_modules": ["torch", "numpy"],
                "resource_degradations_used": ["reduce_batch_size"],
                "resource_degradation_notes": [
                    "Kept required components intact while lowering the batch size."
                ],
            }
        },
        executor_output_payload={
            "commands_run": ["python run_stage1_experiment.py"],
        },
        run_manifest_payload={
            "code_entrypoints": [
                "/workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py"
            ],
        },
        dataset_manifest_payload={
            "data_source": {
                "source": "ai4s_datasets",
                "dataset_name": "protein_structures_small_proxy",
                "dataset_id": "ai4s_datasets::protein_structures_small_proxy",
                "citation": "Local AI4S dataset catalog entry.",
            }
        },
        artifact_layout={
            "canonical_container_paths": {
                "metrics_json": "/workspace/project/results/demo_scope/metrics.json",
            }
        },
    )

    assert fingerprint["verification_status"] == "verified"
    assert fingerprint["host_observed"]["entrypoint"].endswith(
        "/stage1/generated/run_stage1_experiment.py"
    )
    assert fingerprint["host_observed"]["command_line"] == "python run_stage1_experiment.py"
    assert "model_class" not in fingerprint["host_observed"]
    assert "checkpoint_id" not in fingerprint["host_observed"]
    assert "imported_modules" not in fingerprint["host_observed"]
    assert fingerprint["executor_reported"]["model_class"] == "ExecutorOnlyModel"
    assert fingerprint["executor_reported"]["resource_degradations_used"] == [
        "reduce_batch_size"
    ]
    assert "resource_degradations_used" not in fingerprint["host_observed"]


def test_runtime_fingerprint_host_observed_prefers_real_run_over_py_compile_probe():
    fingerprint = normalize_runtime_fingerprint(
        current_stage="stage1_basic_validation",
        artifact_scope_id="demo_scope",
        candidate_payload={
            "executor_reported": {
                "entrypoint": "/workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py",
                "command_line": "/workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py",
            }
        },
        executor_output_payload={
            "commands_run": [
                "python -m py_compile /workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py",
                "python -m py_compile /workspace/project/results/demo_scope/stage1/validate_stage1_artifacts.py",
                "python /workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py",
            ],
        },
        run_manifest_payload={
            "code_entrypoints": [
                "/workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py"
            ],
        },
        dataset_manifest_payload={
            "data_source": {
                "source": "local:ai4s_datasets/*.pdb",
                "dataset_name": "protein_structures",
                "dataset_id": "ai4s_datasets::protein_structures",
                "citation": "Local AI4S dataset catalog entry.",
            }
        },
        artifact_layout={
            "canonical_container_paths": {
                "metrics_json": "/workspace/project/results/demo_scope/metrics.json",
            }
        },
    )

    assert fingerprint["verification_status"] == "verified"
    assert (
        fingerprint["host_observed"]["command_line"]
        == "python /workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py"
    )
    assert "conflict" not in " ".join(fingerprint["verification_notes"]).lower()


def test_validation_design_review_resource_guidance_surfaces_in_summary():
    review = build_validation_design_review(
        current_stage="stage1_basic_validation",
        hypothesis="Demo hypothesis",
        domain="protein_structure",
        user_goal="Validate a small real-data slice",
        objective_context={
            "summary": "Run the smallest faithful slice on constrained hardware.",
            "resource_constraints": {
                "local_hardware": {
                    "gpu_memory_gb": 6,
                    "storage_budget_gb": 40,
                    "dependency_budget_gb": 10,
                    "allow_cpu_fallback": True,
                },
                "notes": [
                    "Avoid heavyweight noncritical downloads on the local machine."
                ],
            },
        },
        input_package={"gpu_mode": "off"},
    )

    fallback_policy = review["method_contract"]["fallback_policy"]
    resource_policy = fallback_policy["resource_degradation_policy"]
    compute_budget = review["targeted_optimization_plan"]["compute_budget"]
    summary = summarize_validation_design_review(review)

    assert fallback_policy["allowed_for_scientific_stage"] is False
    assert (
        "Resource degradation is not treated as fallback"
        in fallback_policy["allowed_for_scientific_stage_clarification"]
    )
    assert resource_policy["allowed_on_scientific_path_if_method_contract_preserved"] is True
    assert "avoid_noncritical_large_checkpoint_download" in resource_policy[
        "allowed_degradations"
    ]
    assert compute_budget["local_hardware"]["gpu_memory_gb"] == 6
    assert compute_budget["local_hardware"]["storage_budget_gb"] == 40
    assert compute_budget["local_hardware"]["dependency_budget_gb"] == 10
    assert compute_budget["unknown_budget_fields_soft_warning_only"] is True
    assert (
        review["engineering_preflight_policy"][
            "successful_preflight_does_not_support_scientific_transition"
        ]
        is True
    )
    assert (
        summary[
            "resource_degradation_allowed_on_scientific_path_if_method_contract_preserved"
        ]
        is True
    )
    assert "avoid_noncritical_large_checkpoint_download" in summary[
        "allowed_resource_degradations"
    ]
    assert summary["unknown_budget_fields_soft_warning_only"] is True
    assert summary["preflight_is_non_claimable"] is True
    assert summary["scientific_transition_requires_minimal_faithful_real_data"] is True


def test_build_review_facets_adds_non_gating_resource_degradation_note():
    review = build_validation_design_review(
        current_stage="stage1_basic_validation",
        hypothesis="Demo hypothesis",
        domain="protein_structure",
        user_goal="Validate a small real-data slice",
    )
    facets = build_review_facets(
        reviewer_output_payload={
            "verdict": "pass",
            "summary": "Method contract satisfied.",
            "hypothesis_faithfulness": {
                "status": "passed",
                "reason": "Required hypothesis components remain intact.",
            },
        },
        runtime_fingerprint={
            "verification_status": "verified",
            "critical_runtime_fields": [
                "dataset_hash",
                "entrypoint",
                "command_line",
                "config_hash",
            ],
            "missing_critical_fields": [],
            "executor_reported": {
                "resource_degradations_used": ["reduce_batch_size"],
                "resource_degradation_notes": [
                    "Kept required components intact while lowering the batch size."
                ],
            },
        },
        artifact_validation={
            "ready": True,
            "details": {
                "dataset_manifest_json": {"is_real_data": True},
            },
        },
        validation_design_review=review,
    )

    note = facets["resource_degradation_review_note"]

    assert "resource_degradation_review_note" in facets
    assert note["executor_reported_degradations"] == ["reduce_batch_size"]
    assert note["potential_method_contract_risk"] == "none"
    assert note["host_action"] == "diagnostic_note_only"
    assert "resource_degradation_review_note".endswith("_verdict") is False
    assert _review_facets_not_blocked(facets) is True


def test_runtime_fingerprint_host_observed_prefers_entrypoint_command_over_setup_reads():
    fingerprint = normalize_runtime_fingerprint(
        current_stage="stage1_basic_validation",
        artifact_scope_id="demo_scope",
        candidate_payload={
            "executor_reported": {
                "entrypoint": "/workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py",
                "command_line": "python /workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py",
            }
        },
        executor_output_payload={
            "commands_run": [
                "cat /workspace/project/experiment_results/codex_runs/demo_scope/executor_brief.json",
                "python /workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py",
                "python /workspace/project/results/demo_scope/stage1/validate_stage1_artifacts.py",
            ],
        },
        run_manifest_payload={
            "code_entrypoints": [
                "/workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py"
            ],
        },
        dataset_manifest_payload={
            "data_source": {
                "source": "local:ai4s_datasets/*.pdb",
                "dataset_name": "protein_structures",
                "dataset_id": "ai4s_datasets::protein_structures",
                "citation": "Local AI4S dataset catalog entry.",
            }
        },
        artifact_layout={
            "canonical_container_paths": {
                "metrics_json": "/workspace/project/results/demo_scope/metrics.json",
            }
        },
    )

    assert fingerprint["verification_status"] == "verified"
    assert (
        fingerprint["host_observed"]["command_line"]
        == "python /workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py"
    )


def test_runtime_fingerprint_treats_bare_script_and_python_wrapper_as_same_command():
    fingerprint = normalize_runtime_fingerprint(
        current_stage="stage1_basic_validation",
        artifact_scope_id="demo_scope",
        candidate_payload={
            "executor_reported": {
                "entrypoint": "/workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py",
                "command_line": "/workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py --dry-run",
            }
        },
        executor_output_payload={
            "commands_run": [
                "python /workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py --dry-run",
            ],
        },
        run_manifest_payload={
            "code_entrypoints": [
                "/workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py"
            ],
        },
        dataset_manifest_payload={
            "data_source": {
                "source": "local:ai4s_datasets/*.pdb",
                "dataset_name": "protein_structures",
                "dataset_id": "ai4s_datasets::protein_structures",
                "citation": "Local AI4S dataset catalog entry.",
            }
        },
        artifact_layout={
            "canonical_container_paths": {
                "metrics_json": "/workspace/project/results/demo_scope/metrics.json",
            }
        },
    )

    assert fingerprint["verification_status"] == "verified"
    assert (
        fingerprint["host_observed"]["command_line"]
        == "python /workspace/project/results/demo_scope/stage1/generated/run_stage1_experiment.py --dry-run"
    )
