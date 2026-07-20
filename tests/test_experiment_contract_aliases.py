from core.experiment_control_contracts import (
    DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY,
    EXPERIMENT_PAPER_ENTRY_POLICY_VALUES,
    EXPERIMENT_STAGE_STATE_MACHINE_VERSION,
    EXPERIMENT_SUPERVISION_DECISION_SCHEMA,
    next_experiment_stage,
    normalize_paper_entry_policy,
    paper_entry_allowed_for_stage,
)
from core.experiment_stage_contracts import (
    EXPERIMENT_STAGE_CONTRACTS,
    EXPERIMENT_STAGE_ORDER,
    build_stage_contract_text,
)
from core.experiment_artifact_contracts import (
    EXPERIMENT_ARTIFACT_CONTRACT,
    EXPERIMENT_ARTIFACT_CONTRACT_VERSION,
)
from core.experiment_writer_contracts import EXPERIMENT_WRITER_CONTRACT_VERSION


def test_experiment_control_contracts_expose_neutral_primary_names():
    assert EXPERIMENT_STAGE_STATE_MACHINE_VERSION == "experiment_stage_machine_v1"
    assert EXPERIMENT_PAPER_ENTRY_POLICY_VALUES == (
        "stage5_only",
        "stage2_or_stage5",
        "stage2_minimal",
    )
    assert DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY == "stage5_only"
    assert next_experiment_stage("stage1_basic_validation") == (
        "stage2_real_dataset_validation"
    )
    assert normalize_paper_entry_policy("unknown") == (
        DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY
    )
    assert (
        paper_entry_allowed_for_stage(
            "stage2_real_dataset_validation",
            policy="stage2_or_stage5",
        )
        is True
    )
    assert (
        paper_entry_allowed_for_stage(
            "stage1_basic_validation",
            policy="stage2_or_stage5",
        )
        is False
    )
    assert "instruction" in EXPERIMENT_SUPERVISION_DECISION_SCHEMA["fields"]


def test_experiment_stage_contracts_expose_neutral_primary_stage_surfaces():
    assert EXPERIMENT_STAGE_ORDER[0] == "stage1_basic_validation"
    assert EXPERIMENT_STAGE_ORDER[-1] == "completed"
    assert "stage2_real_dataset_validation" in EXPERIMENT_STAGE_CONTRACTS
    assert "hypothesis-faithful" in build_stage_contract_text(
        "stage2_real_dataset_validation"
    )


def test_experiment_artifact_and_writer_contracts_expose_neutral_primary_surfaces():
    assert EXPERIMENT_ARTIFACT_CONTRACT_VERSION == "experiment_artifact_contract_v2"
    assert EXPERIMENT_WRITER_CONTRACT_VERSION == "experiment_writer_contract_v1"
    assert "metrics_json" in EXPERIMENT_ARTIFACT_CONTRACT
