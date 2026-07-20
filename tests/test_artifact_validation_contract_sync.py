from core.artifact_validator import (
    ARTIFACT_VALIDATION_CONTRACT_VERSION,
    _normalize_run_manifest_validation_payload,
    build_stage_artifact_validation_contract,
    get_stage_run_manifest_evidence_fields,
    get_stage_run_manifest_validation_fields,
)
from core.experiment_artifact_contracts import build_stage_evidence_rows_path
from core.experiment_stage_contracts import EXPERIMENT_STAGE_ORDER
from core.experiment_writer_contracts import build_stage_writer_contract


def test_exported_validator_contract_uses_expected_stage_specific_capture_semantics():
    common_validation_fields = [
        "validator_script",
        "validation_report_path",
        "validator_status",
        "validator_exit_code",
    ]
    expected = {
        "stage1_basic_validation": {
            "location": "validation",
            "manifest_required_fields": [],
            "required_fields": common_validation_fields,
            "enforced_by": "artifact_validation_summary",
        },
        "stage2_real_dataset_validation": {
            "location": "stage_evidence.stage2_artifact_validation",
            "manifest_required_fields": [],
            "required_fields": common_validation_fields,
            "enforced_by": "stage2_stage_evidence_and_artifact_validation_summary",
        },
        "stage3_systematic_tuning": {
            "location": "validation",
            "manifest_required_fields": common_validation_fields,
            "required_fields": common_validation_fields,
            "enforced_by": "run_manifest_validation_and_artifact_validation_summary",
        },
        "stage4_research_exploration": {
            "location": "validation",
            "manifest_required_fields": common_validation_fields,
            "required_fields": common_validation_fields,
            "enforced_by": "run_manifest_validation_and_artifact_validation_summary",
        },
        "stage5_component_ablation": {
            "location": "validation",
            "manifest_required_fields": common_validation_fields,
            "required_fields": common_validation_fields,
            "enforced_by": "run_manifest_validation_and_artifact_validation_summary",
        },
    }

    for stage_name, expected_capture in expected.items():
        contract = build_stage_artifact_validation_contract(stage_name)
        validation_capture = contract["run_manifest_contract"]["validation_capture"]

        assert contract["contract_version"] == ARTIFACT_VALIDATION_CONTRACT_VERSION
        assert contract["stage"] == stage_name
        assert validation_capture["location"] == expected_capture["location"]
        assert (
            validation_capture["manifest_required_fields"]
            == expected_capture["manifest_required_fields"]
        )
        assert validation_capture["required_fields"] == expected_capture["required_fields"]
        assert validation_capture["enforced_by"] == expected_capture["enforced_by"]


def test_exported_validator_contract_stays_aligned_with_current_writer_contract():
    for stage_name in EXPERIMENT_STAGE_ORDER:
        validator_contract = build_stage_artifact_validation_contract(stage_name)
        writer_contract = build_stage_writer_contract(stage_name)

        validator_run_manifest = validator_contract["run_manifest_contract"]
        writer_run_manifest = writer_contract["run_manifest_contract"]
        validator_validation_capture = validator_run_manifest["validation_capture"]
        writer_validation_capture = writer_run_manifest["validation_capture"]

        assert (
            validator_run_manifest["stage_evidence_fields"]
            == writer_run_manifest["stage_evidence_fields"]
        )
        assert (
            validator_run_manifest["evidence_field_contracts"]
            == writer_run_manifest["evidence_field_contracts"]
        )
        assert validator_validation_capture["location"] == writer_validation_capture["location"]
        assert (
            validator_validation_capture["validator_read_locations"]
            == writer_validation_capture["validator_read_locations"]
        )
        assert (
            validator_validation_capture["required_fields"]
            == writer_validation_capture["required_fields"]
        )


def test_validator_field_selection_helpers_read_exported_contract():
    for stage_name in EXPERIMENT_STAGE_ORDER:
        contract = build_stage_artifact_validation_contract(stage_name)
        run_manifest_contract = contract["run_manifest_contract"]
        validation_capture = run_manifest_contract["validation_capture"]

        assert get_stage_run_manifest_evidence_fields(stage_name) == tuple(
            run_manifest_contract["stage_evidence_fields"]
        )
        assert get_stage_run_manifest_validation_fields(stage_name) == tuple(
            validation_capture["manifest_required_fields"]
        )


def test_validation_capture_normalization_reads_exported_locations_without_changing_stage_behavior():
    stage2_payload = {
        "validation": {
            "validator_script": "should_not_be_used.py",
        },
        "stage_evidence": {
            "stage2_artifact_validation": {
                "script_path": "nested_stage2_validator.py",
                "report_path": "nested_stage2_report.json",
                "status": "passed",
                "exit_code": 0,
            }
        },
    }
    stage3_payload = {
        "validation": {
            "validator_script": "stage3_validator.py",
            "validation_report_path": "stage3_report.json",
            "validator_status": "passed",
            "validator_exit_code": 0,
        },
        "stage_evidence": {
            "stage2_artifact_validation": {
                "validator_script": "should_not_be_used.py",
            }
        },
    }
    stage3_legacy_payload = {
        "stage_evidence": {
            "validation": {
                "validator_script": "legacy_stage3_validator.py",
                "validation_report_path": "legacy_stage3_report.json",
                "validator_status": "passed",
                "validator_exit_code": 0,
            }
        }
    }
    stage1_payload = {}

    assert _normalize_run_manifest_validation_payload(
        stage1_payload,
        stage_name="stage1_basic_validation",
    ) == {}
    assert _normalize_run_manifest_validation_payload(
        stage2_payload,
        stage_name="stage2_real_dataset_validation",
    ) == {
        "validator_script": "nested_stage2_validator.py",
        "validation_report_path": "nested_stage2_report.json",
        "validator_status": "passed",
        "validator_exit_code": 0,
        "script_path": "nested_stage2_validator.py",
        "report_path": "nested_stage2_report.json",
        "status": "passed",
        "exit_code": 0,
    }
    assert _normalize_run_manifest_validation_payload(
        stage3_payload,
        stage_name="stage3_systematic_tuning",
    ) == stage3_payload["validation"]
    assert _normalize_run_manifest_validation_payload(
        stage3_legacy_payload,
        stage_name="stage3_systematic_tuning",
    ) == stage3_legacy_payload["stage_evidence"]["validation"]


def test_exported_evidence_rows_contract_tracks_stage1_stage2_row_families():
    expected = {
        "stage1_basic_validation": ["trial_row", "parameter_row", "limitation_row"],
        "stage2_real_dataset_validation": ["cohort_row", "paired_row"],
        "stage3_systematic_tuning": [],
    }

    for stage_name, expected_row_types in expected.items():
        validator_contract = build_stage_artifact_validation_contract(stage_name)
        writer_contract = build_stage_writer_contract(stage_name)
        validator_evidence_rows = validator_contract["evidence_rows_contract"]
        writer_evidence_rows = writer_contract["evidence_rows_contract"]

        assert validator_evidence_rows["stage_row_types"] == expected_row_types
        assert writer_evidence_rows == validator_evidence_rows
        assert validator_evidence_rows["path"] == build_stage_evidence_rows_path(
            stage_name
        )
        assert validator_evidence_rows["required"] is bool(expected_row_types)
