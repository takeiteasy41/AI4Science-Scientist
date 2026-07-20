from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _normalize_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _normalize_unique_string_list(value: Any) -> list[str]:
    return sorted(set(_normalize_string_list(value)))


def _strict_normalize_string(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("expected string")
    return value.strip()


def _strict_normalize_optional_string(value: Any) -> str | None:
    if value is None:
        return None
    return _strict_normalize_string(value)


def _strict_normalize_unique_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise ValueError("expected list of strings")
    normalized: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError("expected list of strings")
        cleaned = item.strip()
        if not cleaned:
            raise ValueError("string list entries must be non-empty")
        normalized.append(cleaned)
    return sorted(set(normalized))


def _strict_normalize_string_list(value: Any) -> list[str]:
    """Validate exact V2 types while preserving the legacy list semantics."""

    if not isinstance(value, list):
        raise ValueError("expected list of strings")
    normalized: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError("expected list of strings")
        cleaned = item.strip()
        if not cleaned:
            raise ValueError("string list entries must be non-empty")
        normalized.append(cleaned)
    return normalized


EXPERIMENT_SCHEMA_ARTIFACT_CONTRACT_VERSION = "experiment_artifact_contract_v2"
EXPERIMENT_SCHEMA_STATE_MACHINE_VERSION = "experiment_stage_machine_v1"
EXPERIMENT_FAILURE_PACKET_SCHEMA_VERSION = "experiment_failure_packet_v1"
EXPERIMENT_FAILURE_PACKET_PROVIDER = "experiment"


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _StrictV2Model(_StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SandboxPolicy(_StrictModel):
    reuse_existing_python: bool = True
    allow_pip_install: bool = True
    allow_new_uv_env: bool = False
    allow_new_conda_env: bool = False


class ResumeContext(_StrictModel):
    resume_requested: bool = False
    resume_from: str = ""
    requested_stage: str = "stage1_basic_validation"
    carry_over_notes: list[str] = Field(default_factory=list)
    sandbox_mode: str = "new"
    sandbox_decision_reason: str = ""
    follow_up_intent: str = ""
    recommended_next_action: str = ""
    state_aware_route: str = ""
    stage_loop: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "resume_from",
        "requested_stage",
        "sandbox_mode",
        "sandbox_decision_reason",
        "follow_up_intent",
        "recommended_next_action",
        "state_aware_route",
        mode="before",
    )
    @classmethod
    def _normalize_string(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("carry_over_notes", mode="before")
    @classmethod
    def _normalize_carry_over_notes(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)

    @field_validator("stage_loop", mode="before")
    @classmethod
    def _normalize_stage_loop(cls, value: Any) -> dict[str, Any]:
        return dict(value) if isinstance(value, dict) else {}


class StageContract(_StrictModel):
    goal: str = ""
    allowed_data: list[str] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list)
    required_evidence: list[str] = Field(default_factory=list)
    optional_contextual_evidence: list[str] = Field(default_factory=list)
    exit_criteria: list[str] = Field(default_factory=list)

    @field_validator(
        "goal",
        mode="before",
    )
    @classmethod
    def _normalize_goal(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator(
        "allowed_data",
        "rules",
        "required_evidence",
        "optional_contextual_evidence",
        "exit_criteria",
        mode="before",
    )
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)


class SandboxPolicyV2(_StrictV2Model):
    """V2-only strict mirror of the live V1 sandbox record.

    V1 deliberately keeps its compatibility coercions.  The V2 shadow must not
    inherit them because a malformed shadow is evidence of an invalid record,
    not a request for reader-side repair.
    """

    reuse_existing_python: bool = True
    allow_pip_install: bool = True
    allow_new_uv_env: bool = False
    allow_new_conda_env: bool = False


class ResumeContextV2(_StrictV2Model):
    resume_requested: bool = False
    resume_from: str = ""
    requested_stage: str = "stage1_basic_validation"
    carry_over_notes: list[str] = Field(default_factory=list)
    sandbox_mode: str = "new"
    sandbox_decision_reason: str = ""
    follow_up_intent: str = ""
    recommended_next_action: str = ""
    state_aware_route: str = ""
    stage_loop: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "resume_from",
        "requested_stage",
        "sandbox_mode",
        "sandbox_decision_reason",
        "follow_up_intent",
        "recommended_next_action",
        "state_aware_route",
        mode="before",
    )
    @classmethod
    def _normalize_string(cls, value: Any) -> str:
        return _strict_normalize_string(value)

    @field_validator("carry_over_notes", mode="before")
    @classmethod
    def _normalize_carry_over_notes(cls, value: Any) -> list[str]:
        return _strict_normalize_string_list(value)

    @field_validator("stage_loop", mode="before")
    @classmethod
    def _validate_stage_loop(cls, value: Any) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise ValueError("stage_loop must be an object")
        if any(not isinstance(key, str) for key in value):
            raise ValueError("stage_loop keys must be strings")
        return value


class StageContractV2(_StrictV2Model):
    goal: str = ""
    allowed_data: list[str] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list)
    required_evidence: list[str] = Field(default_factory=list)
    optional_contextual_evidence: list[str] = Field(default_factory=list)
    exit_criteria: list[str] = Field(default_factory=list)

    @field_validator("goal", mode="before")
    @classmethod
    def _normalize_goal(cls, value: Any) -> str:
        return _strict_normalize_string(value)

    @field_validator(
        "allowed_data",
        "rules",
        "required_evidence",
        "optional_contextual_evidence",
        "exit_criteria",
        mode="before",
    )
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _strict_normalize_string_list(value)


class StagePolicy(_StrictModel):
    schema_version: str = "stage_policy_v1"
    stage_sequence: list[str] = Field(default_factory=list)
    stage_transition_map: dict[str, str] = Field(default_factory=dict)
    terminal_stage: str = "stage5_component_ablation"
    canonical_stage_sequence: list[str] = Field(default_factory=list)

    @field_validator("schema_version", "terminal_stage", mode="before")
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("stage_sequence", "canonical_stage_sequence", mode="before")
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)

    @field_validator("stage_transition_map", mode="before")
    @classmethod
    def _normalize_transition_map(cls, value: Any) -> dict[str, str]:
        if not isinstance(value, dict):
            return {}
        return {
            str(key).strip(): str(item).strip()
            for key, item in value.items()
            if str(key).strip() and str(item).strip()
        }


class ExperimentSpec(_StrictModel):
    schema_version: Literal["experiment_spec_v1"] = "experiment_spec_v1"
    hypothesis: str
    domain: str
    user_goal: str = ""
    current_stage: str = "stage1_basic_validation"
    artifact_scope_id: str = ""
    resume_context: ResumeContext = Field(default_factory=ResumeContext)
    requirements: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    dataset_policy: str
    gpu_mode: str = "off"
    sandbox_policy: SandboxPolicy = Field(default_factory=SandboxPolicy)
    expected_artifacts: list[str] = Field(default_factory=list)
    stage_contracts: dict[str, StageContract] = Field(default_factory=dict)
    stage_runtime_configs: dict[str, dict[str, Any]] = Field(default_factory=dict)
    artifact_contract_version: str = EXPERIMENT_SCHEMA_ARTIFACT_CONTRACT_VERSION
    paper_entry_policy: str = "stage5_only"

    @field_validator(
        "schema_version",
        "hypothesis",
        "domain",
        "user_goal",
        "current_stage",
        "artifact_scope_id",
        "dataset_policy",
        "gpu_mode",
        "artifact_contract_version",
        "paper_entry_policy",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator(
        "requirements",
        "constraints",
        "expected_artifacts",
        mode="before",
    )
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)

    @field_validator("stage_runtime_configs", mode="before")
    @classmethod
    def _normalize_stage_runtime_configs(
        cls,
        value: Any,
    ) -> dict[str, dict[str, Any]]:
        if not isinstance(value, dict):
            return {}
        normalized: dict[str, dict[str, Any]] = {}
        for key, item in value.items():
            normalized_key = str(key).strip()
            if not normalized_key or not isinstance(item, dict):
                continue
            normalized[normalized_key] = dict(item)
        return normalized


class DomainContextBindingV2(_StrictV2Model):
    schema_version: Literal["domain_context_binding_v1"] = (
        "domain_context_binding_v1"
    )
    context_schema_version: Literal["domain_context_v2"] = "domain_context_v2"
    context_hash: str
    snapshot: dict[str, Any]

    @field_validator("context_hash", mode="before")
    @classmethod
    def _normalize_context_hash(cls, value: Any) -> str:
        return _strict_normalize_string(value)


class EvidenceProvenanceRefV2(_StrictV2Model):
    schema_version: Literal["evidence_provenance_ref_v2"] = (
        "evidence_provenance_ref_v2"
    )
    origin_type: str
    origin_id: str
    origin_version: str
    access_policy: str
    source_refs: list[str]
    payload_hash: str

    @field_validator(
        "origin_type",
        "origin_id",
        "origin_version",
        "access_policy",
        "payload_hash",
        mode="before",
    )
    @classmethod
    def _normalize_strings(cls, value: Any) -> str:
        return _strict_normalize_string(value)

    @field_validator("source_refs", mode="before")
    @classmethod
    def _normalize_source_refs(cls, value: Any) -> list[str]:
        return _strict_normalize_unique_string_list(value)


class EvidenceLineageFlagsV2(_StrictV2Model):
    schema_version: Literal["evidence_lineage_flags_v2"] = (
        "evidence_lineage_flags_v2"
    )
    is_synthetic: bool | None
    is_simulation: bool | None
    is_deidentified: bool | None
    is_external: bool | None
    contains_sensitive_data: bool | None
    source_refs: list[str]
    payload_hash: str

    @field_validator("payload_hash", mode="before")
    @classmethod
    def _normalize_payload_hash(cls, value: Any) -> str:
        return _strict_normalize_string(value)

    @field_validator("source_refs", mode="before")
    @classmethod
    def _normalize_source_refs(cls, value: Any) -> list[str]:
        return _strict_normalize_unique_string_list(value)


class SelectedEvidenceSourceV2(_StrictV2Model):
    source_id: str
    evidence_class: str
    role: str
    provenance: EvidenceProvenanceRefV2
    lineage_flags: EvidenceLineageFlagsV2
    source_refs: list[str]
    source_payload_hash: str
    validator_profile_key: str
    validator_profile_version: str
    payload_hash: str

    @field_validator(
        "source_id",
        "evidence_class",
        "role",
        "source_payload_hash",
        "validator_profile_key",
        "validator_profile_version",
        "payload_hash",
        mode="before",
    )
    @classmethod
    def _normalize_strings(cls, value: Any) -> str:
        return _strict_normalize_string(value)

    @field_validator("source_refs", mode="before")
    @classmethod
    def _normalize_source_refs(cls, value: Any) -> list[str]:
        return _strict_normalize_unique_string_list(value)


class RequestedValidationTargetV2(_StrictV2Model):
    target_id: str
    target_type: str
    description: str
    source_refs: list[str]

    @field_validator("target_id", "target_type", "description", mode="before")
    @classmethod
    def _normalize_strings(cls, value: Any) -> str:
        return _strict_normalize_string(value)

    @field_validator("source_refs", mode="before")
    @classmethod
    def _normalize_source_refs(cls, value: Any) -> list[str]:
        return _strict_normalize_unique_string_list(value)


class ExternalValidationRequirementV2(_StrictV2Model):
    requirement_id: str
    requirement_type: str
    description: str
    required_for_claim_types: list[str]
    source_refs: list[str]

    @field_validator(
        "requirement_id",
        "requirement_type",
        "description",
        mode="before",
    )
    @classmethod
    def _normalize_strings(cls, value: Any) -> str:
        return _strict_normalize_string(value)

    @field_validator(
        "required_for_claim_types",
        "source_refs",
        mode="before",
    )
    @classmethod
    def _normalize_lists(cls, value: Any) -> list[str]:
        return _strict_normalize_unique_string_list(value)


class EvaluationProtocolRefV2(_StrictV2Model):
    schema_version: Literal["evaluation_protocol_ref_v2"] = (
        "evaluation_protocol_ref_v2"
    )
    protocol_key: str
    protocol_version: str
    source_refs: list[str]
    payload_hash: str

    @field_validator(
        "protocol_key",
        "protocol_version",
        "payload_hash",
        mode="before",
    )
    @classmethod
    def _normalize_strings(cls, value: Any) -> str:
        return _strict_normalize_string(value)

    @field_validator("source_refs", mode="before")
    @classmethod
    def _normalize_source_refs(cls, value: Any) -> list[str]:
        return _strict_normalize_unique_string_list(value)


class RiskPolicyV2(_StrictV2Model):
    schema_version: Literal["risk_policy_v2"] = "risk_policy_v2"
    policy_key: str
    policy_version: str
    risk_flags: list[str]
    required_controls: list[str]
    source_refs: list[str]
    payload_hash: str

    @field_validator(
        "policy_key",
        "policy_version",
        "payload_hash",
        mode="before",
    )
    @classmethod
    def _normalize_strings(cls, value: Any) -> str:
        return _strict_normalize_string(value)

    @field_validator(
        "risk_flags",
        "required_controls",
        "source_refs",
        mode="before",
    )
    @classmethod
    def _normalize_lists(cls, value: Any) -> list[str]:
        return _strict_normalize_unique_string_list(value)


class ClaimPolicyV2(_StrictV2Model):
    schema_version: Literal["claim_policy_v2"] = "claim_policy_v2"
    policy_version: str
    maximum_permitted_claim_types: list[str]
    source_refs: list[str]
    payload_hash: str

    @field_validator("policy_version", "payload_hash", mode="before")
    @classmethod
    def _normalize_strings(cls, value: Any) -> str:
        return _strict_normalize_string(value)

    @field_validator(
        "maximum_permitted_claim_types",
        "source_refs",
        mode="before",
    )
    @classmethod
    def _normalize_lists(cls, value: Any) -> list[str]:
        return _strict_normalize_unique_string_list(value)


class RunLocalTaskContractV2(_StrictV2Model):
    schema_version: Literal["run_local_task_contract_v2"] = (
        "run_local_task_contract_v2"
    )
    status: Literal["ready", "blocked", "unsupported"]
    status_reason_codes: list[str]
    task_descriptor: str
    routing_identity_hash: str
    capability_resolution_hash: str
    hypothesis_hash: str
    primary_capability_key: str | None
    auxiliary_capability_keys: list[str]
    execution_mode: str
    evaluation_protocol: EvaluationProtocolRefV2
    risk_policy: RiskPolicyV2
    allowed_evidence_classes: list[str]
    selected_evidence_sources: list[SelectedEvidenceSourceV2]
    requested_validation_targets: list[RequestedValidationTargetV2]
    claim_policy: ClaimPolicyV2
    external_execution_required: bool
    external_validation_requirements: list[ExternalValidationRequirementV2]
    source_refs: list[str]
    payload_hash: str

    @field_validator(
        "task_descriptor",
        "routing_identity_hash",
        "capability_resolution_hash",
        "hypothesis_hash",
        "primary_capability_key",
        "execution_mode",
        "payload_hash",
        mode="before",
    )
    @classmethod
    def _normalize_strings(cls, value: Any) -> str | None:
        return _strict_normalize_optional_string(value)

    @field_validator(
        "status_reason_codes",
        "auxiliary_capability_keys",
        "allowed_evidence_classes",
        "source_refs",
        mode="before",
    )
    @classmethod
    def _normalize_lists(cls, value: Any) -> list[str]:
        return _strict_normalize_unique_string_list(value)


class ExperimentSpecV2(ExperimentSpec):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal["experiment_spec_v2"] = "experiment_spec_v2"
    resume_context: ResumeContextV2 = Field(default_factory=ResumeContextV2)
    sandbox_policy: SandboxPolicyV2 = Field(default_factory=SandboxPolicyV2)
    stage_contracts: dict[str, StageContractV2] = Field(default_factory=dict)
    stage_runtime_configs: dict[str, dict[str, Any]] = Field(default_factory=dict)
    domain_context: DomainContextBindingV2
    run_local_task_contract: RunLocalTaskContractV2

    @model_validator(mode="before")
    @classmethod
    def _reject_v1_field_type_coercion(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        for field_name in (
            "schema_version",
            "hypothesis",
            "domain",
            "user_goal",
            "current_stage",
            "artifact_scope_id",
            "dataset_policy",
            "gpu_mode",
            "artifact_contract_version",
            "paper_entry_policy",
        ):
            if field_name in value and not isinstance(value[field_name], str):
                raise ValueError(f"{field_name} must be a string in ExperimentSpecV2")
        for field_name in ("requirements", "constraints", "expected_artifacts"):
            if field_name not in value:
                continue
            _strict_normalize_unique_string_list(value[field_name])
        for field_name in (
            "resume_context",
            "sandbox_policy",
            "stage_contracts",
            "stage_runtime_configs",
            "domain_context",
            "run_local_task_contract",
        ):
            if field_name in value and not isinstance(value[field_name], dict):
                raise ValueError(f"{field_name} must be an object in ExperimentSpecV2")
        stage_contracts = value.get("stage_contracts")
        if isinstance(stage_contracts, dict):
            for stage_name, stage_contract in stage_contracts.items():
                if not isinstance(stage_name, str) or not stage_name.strip():
                    raise ValueError(
                        "stage_contracts keys must be non-empty strings in "
                        "ExperimentSpecV2"
                    )
                if not isinstance(stage_contract, dict):
                    raise ValueError(
                        f"stage_contracts.{stage_name} must be an object in "
                        "ExperimentSpecV2"
                    )
        stage_runtime_configs = value.get("stage_runtime_configs")
        if isinstance(stage_runtime_configs, dict):
            for stage_name, runtime_config in stage_runtime_configs.items():
                if not isinstance(stage_name, str) or not stage_name.strip():
                    raise ValueError(
                        "stage_runtime_configs keys must be non-empty strings in "
                        "ExperimentSpecV2"
                    )
                if not isinstance(runtime_config, dict):
                    raise ValueError(
                        f"stage_runtime_configs.{stage_name} must be an object in "
                        "ExperimentSpecV2"
                    )
        return value


class ExperimentSpecV2ComparisonV1(_StrictV2Model):
    schema_version: Literal["experiment_spec_v2_comparison_v1"] = (
        "experiment_spec_v2_comparison_v1"
    )
    comparison_status: Literal[
        "equivalent_projection",
        "projection_mismatch",
        "invalid_v2",
    ]
    v1_hash: str
    v2_hash: str | None
    projected_v1_hash: str | None
    projection_equal: bool | None
    difference_paths: list[str]
    error_codes: list[str]
    payload_hash: str

    @field_validator(
        "v1_hash",
        "v2_hash",
        "projected_v1_hash",
        "payload_hash",
        mode="before",
    )
    @classmethod
    def _normalize_hashes(cls, value: Any) -> str | None:
        return _strict_normalize_optional_string(value)

    @field_validator("difference_paths", "error_codes", mode="before")
    @classmethod
    def _normalize_lists(cls, value: Any) -> list[str]:
        return _strict_normalize_unique_string_list(value)


class StageStatusEntry(_StrictModel):
    status: Literal["pending", "in_progress", "completed"] = "pending"
    exit_criteria: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)

    @field_validator("exit_criteria", "evidence", mode="before")
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)


class StageSnapshot(_StrictModel):
    schema_version: str = "stage_state_v1"
    state_machine_version: str = EXPERIMENT_SCHEMA_STATE_MACHINE_VERSION
    requested_stage: str = "stage1_basic_validation"
    current_stage: str = "stage1_basic_validation"
    target_domain: str = "unknown"
    completed: bool = False
    current_stage_exit_ready: bool = False
    stage_transition_candidate: bool = False
    candidate_next_stage: str = "stage2_real_dataset_validation"
    completed_stages: list[str] = Field(default_factory=list)
    needs_transition_to_stage2: bool = False
    next_action: str = "continue_current_stage"
    supervisor_allow_paper_entry: bool = False
    stage_status: dict[str, StageStatusEntry] = Field(default_factory=dict)

    @field_validator(
        "schema_version",
        "state_machine_version",
        "requested_stage",
        "current_stage",
        "target_domain",
        "candidate_next_stage",
        "next_action",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("completed_stages", mode="before")
    @classmethod
    def _normalize_completed_stages(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)


class SupervisionDecision(_StrictModel):
    schema_version: str = "supervision_decision_v1"
    decision_type: Literal[
        "continue",
        "repair",
        "switch_dataset",
        "request_artifacts",
        "transition_stage",
        "finalize_stage",
        "complete_run",
    ] = "continue"
    current_stage: str = "stage1_basic_validation"
    next_stage: str = "stage1_basic_validation"
    next_action: str = "continue_current_stage"
    immediate_priority: str = "continue_current_stage"
    requires_artifact_regeneration: bool = False
    requires_dataset_switch: bool = False
    allow_stage_exit: bool = False
    allow_paper_entry: bool = False
    missing_artifacts: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    rationale: str = ""
    instruction: str = ""
    source: str = ""

    @field_validator(
        "schema_version",
        "current_stage",
        "next_stage",
        "next_action",
        "immediate_priority",
        "rationale",
        "instruction",
        "source",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("missing_artifacts", "evidence", mode="before")
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)


class ArtifactFileStatus(_StrictModel):
    path: str = ""
    present: bool = False
    ready: bool = False
    parsed: bool = False
    error: str = ""
    has_numeric_metrics: bool = False
    has_data_source: bool = False
    has_data_source_provenance: bool = False
    is_real_data: bool = False
    is_synthetic: Any = None
    source: str = ""
    dataset_name: str = ""
    stage_name: str = ""
    final_status: str = ""
    nonempty: bool = False
    missing_fields: list[str] = Field(default_factory=list)
    validation_errors: list[str] = Field(default_factory=list)
    stage_evidence_ready: bool = False
    stage_evidence_missing_fields: list[str] = Field(default_factory=list)
    stage_evidence: dict[str, Any] = Field(default_factory=dict)
    data_source: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "path",
        "error",
        "source",
        "dataset_name",
        "stage_name",
        "final_status",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator(
        "missing_fields",
        "validation_errors",
        "stage_evidence_missing_fields",
        mode="before",
    )
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)

    @field_validator("stage_evidence", "data_source", mode="before")
    @classmethod
    def _normalize_dict_fields(cls, value: Any) -> dict[str, Any]:
        return value if isinstance(value, dict) else {}


class ArtifactProbe(_StrictModel):
    schema_version: str = "artifact_probe_v1"
    ready: bool = False
    missing: list[str] = Field(default_factory=list)
    invalid: list[str] = Field(default_factory=list)
    details: dict[str, ArtifactFileStatus] = Field(default_factory=dict)

    @field_validator("schema_version", mode="before")
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("missing", "invalid", mode="before")
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)

    @field_validator("details", mode="before")
    @classmethod
    def _normalize_details(cls, value: Any) -> dict[str, ArtifactFileStatus]:
        if not isinstance(value, dict):
            return {}
        normalized: dict[str, ArtifactFileStatus] = {}
        for key, item in value.items():
            key_text = str(key).strip()
            if not key_text or not isinstance(item, dict):
                continue
            normalized[key_text] = ArtifactFileStatus.model_validate(item)
        return normalized


class ArtifactValidationResult(_StrictModel):
    schema_version: str = "artifact_validation_v1"
    ok: bool = False
    files_present: bool = False
    schema_valid: bool = False
    metrics_nonempty: bool = False
    missing: list[str] = Field(default_factory=list)
    schema_errors: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("schema_version", mode="before")
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("missing", "schema_errors", mode="before")
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)

    @field_validator("details", mode="before")
    @classmethod
    def _normalize_details(cls, value: Any) -> dict[str, Any]:
        return value if isinstance(value, dict) else {}


class ScientificAssessment(_StrictModel):
    technical_success: bool = False
    authentic_real_data: bool = False
    config_truthful: bool = False
    domain_relevant_data: bool = True
    domain_relevance: dict[str, Any] = Field(default_factory=dict)
    scientific_useful: bool = False
    verdict: str = ""
    target_metric: str = ""
    target_value: float | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    issues: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)

    @field_validator("verdict", "target_metric", mode="before")
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("target_value", mode="before")
    @classmethod
    def _normalize_optional_float(cls, value: Any) -> float | None:
        if value in (None, ""):
            return None
        try:
            return float(value)
        except Exception:
            return None

    @field_validator("issues", "recommendations", mode="before")
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)

    @field_validator("domain_relevance", "metrics", mode="before")
    @classmethod
    def _normalize_dict_fields(cls, value: Any) -> dict[str, Any]:
        return value if isinstance(value, dict) else {}


class ObjectiveEvaluation(_StrictModel):
    contract_version: str = "objective_contract_v1"
    objective_type: str = "validate_feasibility"
    status: str = "unmet"
    satisfied: bool = False
    reason: str = ""
    score: float = 0.0
    primary_metric: str = ""
    target_metric: str = ""
    target_value: float | None = None
    comparison: str = ""
    metric_value: float | None = None
    optimization_direction: str = ""
    baseline_source: str = ""
    baseline_confidence: str = ""
    technical_success: bool = False
    scientific_useful: bool = False
    authentic_real_data: bool = False
    config_truthful: bool = False
    domain_relevant_data: bool = True
    blocking_issues: list[str] = Field(default_factory=list)
    gap_to_target: float | None = None
    gap_ratio: float | None = None
    remaining_gap: float | None = None
    stop_condition_met: bool = False
    stop_conditions: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "contract_version",
        "objective_type",
        "status",
        "reason",
        "primary_metric",
        "target_metric",
        "comparison",
        "optimization_direction",
        "baseline_source",
        "baseline_confidence",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("score", mode="before")
    @classmethod
    def _normalize_score(cls, value: Any) -> float:
        if value in (None, ""):
            return 0.0
        try:
            return float(value)
        except Exception:
            return 0.0

    @field_validator(
        "target_value",
        "metric_value",
        "gap_to_target",
        "gap_ratio",
        "remaining_gap",
        mode="before",
    )
    @classmethod
    def _normalize_optional_float(cls, value: Any) -> float | None:
        if value in (None, ""):
            return None
        try:
            return float(value)
        except Exception:
            return None

    @field_validator("blocking_issues", mode="before")
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)

    @field_validator("stop_conditions", mode="before")
    @classmethod
    def _normalize_dict_fields(cls, value: Any) -> dict[str, Any]:
        return value if isinstance(value, dict) else {}


class StageGateContext(_StrictModel):
    stage_snapshot_available: bool = False
    stage_completion_source: str = ""
    current_stage: str = "unknown"
    candidate_next_stage: str = ""
    stage2_completed: bool = False

    @field_validator(
        "stage_completion_source",
        "current_stage",
        "candidate_next_stage",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()


class ArtifactSummary(_StrictModel):
    artifact_root: str = ""
    metrics_json: str = ""
    structured_metrics_json: str = ""
    dataset_manifest_json: str = ""
    dataset_fingerprint_json: str = ""
    run_manifest_json: str = ""
    result_file: str = ""

    @field_validator(
        "artifact_root",
        "metrics_json",
        "structured_metrics_json",
        "dataset_manifest_json",
        "dataset_fingerprint_json",
        "run_manifest_json",
        "result_file",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()


class ExecutionAssessment(_StrictModel):
    status: str = "unknown"
    metrics: dict[str, Any] = Field(default_factory=dict)
    metrics_source: str = ""
    analysis: str = ""
    scientific_assessment: ScientificAssessment = Field(
        default_factory=ScientificAssessment
    )
    result_file: str = ""
    artifact_summary: ArtifactSummary = Field(default_factory=ArtifactSummary)
    objective_assessment: ObjectiveEvaluation = Field(
        default_factory=ObjectiveEvaluation
    )
    scientific_completion_ready: bool = False
    domain: str = ""
    stage_gate_context: StageGateContext = Field(default_factory=StageGateContext)

    @field_validator("status", "metrics_source", "analysis", "result_file", "domain", mode="before")
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("metrics", mode="before")
    @classmethod
    def _normalize_metrics(cls, value: Any) -> dict[str, Any]:
        return value if isinstance(value, dict) else {}


class SummaryStageHint(_StrictModel):
    available: bool = False
    current_stage: str = ""
    candidate_next_stage: str = ""
    stage2_completed: bool = False
    default_terminal_stage: str = ""
    default_terminal_stage_completed: bool = False

    @field_validator(
        "current_stage",
        "candidate_next_stage",
        "default_terminal_stage",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()


class PaperGateVerdict(_StrictModel):
    ready: bool = False
    blocking_issues: list[str] = Field(default_factory=list)
    ignored_blocking_issues: list[str] = Field(default_factory=list)
    runtime_status: str = "unknown"
    artifact_status: str = "unavailable"
    metric_status: str = "unavailable"
    analysis_status: str = "unknown"
    paper_gate_mode: str = "strict"
    stage2_completed: bool = False
    stage_snapshot_available: bool = False
    supervisor_allow_paper_entry: bool | None = None
    current_stage: str = "unknown"
    stage_completion_source: str = ""
    default_terminal_stage: str = ""
    default_terminal_stage_completed: bool = False
    summary_stage_hint: SummaryStageHint = Field(default_factory=SummaryStageHint)
    state_consistency_warnings: list[str] = Field(default_factory=list)

    @field_validator(
        "runtime_status",
        "artifact_status",
        "metric_status",
        "analysis_status",
        "paper_gate_mode",
        "current_stage",
        "stage_completion_source",
        "default_terminal_stage",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator(
        "blocking_issues",
        "ignored_blocking_issues",
        "state_consistency_warnings",
        mode="before",
    )
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)

    @field_validator("supervisor_allow_paper_entry", mode="before")
    @classmethod
    def _normalize_optional_bool(cls, value: Any) -> bool | None:
        if value is None:
            return None
        return bool(value)


class FailurePacket(_StrictModel):
    schema_version: str = EXPERIMENT_FAILURE_PACKET_SCHEMA_VERSION
    provider: str = EXPERIMENT_FAILURE_PACKET_PROVIDER
    failure_type: str = ""
    failure_stage: str = ""
    summary: str = ""
    execution_status: str = "unknown"
    runtime_status: str = "unknown"
    artifact_status: str = "unavailable"
    metric_status: str = "unavailable"
    current_stage: str = "unknown"
    next_action: str = ""
    blocking_issues: list[str] = Field(default_factory=list)
    missing_artifacts: list[str] = Field(default_factory=list)
    invalid_artifacts: list[str] = Field(default_factory=list)
    latest_error: str = ""
    latest_observation_error: str = ""
    latest_message_excerpt: str = ""
    run_id: str = ""
    sandbox_id: str = ""
    artifact_root: str = ""
    dataset_selection: dict[str, Any] = Field(default_factory=dict)
    data_source: dict[str, Any] = Field(default_factory=dict)
    supervision_decision: SupervisionDecision = Field(
        default_factory=SupervisionDecision
    )
    objective_assessment: ObjectiveEvaluation = Field(
        default_factory=ObjectiveEvaluation
    )
    scientific_assessment: ScientificAssessment = Field(
        default_factory=ScientificAssessment
    )

    @field_validator(
        "schema_version",
        "provider",
        "failure_type",
        "failure_stage",
        "summary",
        "execution_status",
        "runtime_status",
        "artifact_status",
        "metric_status",
        "current_stage",
        "next_action",
        "latest_error",
        "latest_observation_error",
        "latest_message_excerpt",
        "run_id",
        "sandbox_id",
        "artifact_root",
        mode="before",
    )
    @classmethod
    def _normalize_string_fields(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator(
        "blocking_issues",
        "missing_artifacts",
        "invalid_artifacts",
        mode="before",
    )
    @classmethod
    def _normalize_list_fields(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)

    @field_validator("dataset_selection", "data_source", mode="before")
    @classmethod
    def _normalize_dict_fields(cls, value: Any) -> dict[str, Any]:
        return value if isinstance(value, dict) else {}


def model_to_payload(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="python")


def normalize_experiment_spec_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(ExperimentSpec.model_validate(payload))


def normalize_run_local_task_contract_v2_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(RunLocalTaskContractV2.model_validate(payload))


def normalize_experiment_spec_v2_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(ExperimentSpecV2.model_validate(payload))


def normalize_experiment_spec_v2_comparison_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(ExperimentSpecV2ComparisonV1.model_validate(payload))


def normalize_stage_snapshot_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(StageSnapshot.model_validate(payload))


def normalize_supervision_decision_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(SupervisionDecision.model_validate(payload))


def normalize_stage_policy_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(StagePolicy.model_validate(payload))


def normalize_artifact_probe_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(ArtifactProbe.model_validate(payload))


def normalize_artifact_validation_result_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(ArtifactValidationResult.model_validate(payload))


def normalize_scientific_assessment_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(ScientificAssessment.model_validate(payload))


def normalize_objective_evaluation_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(ObjectiveEvaluation.model_validate(payload))


def normalize_stage_gate_context_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(StageGateContext.model_validate(payload))


def normalize_artifact_summary_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(ArtifactSummary.model_validate(payload))


def normalize_execution_assessment_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(ExecutionAssessment.model_validate(payload))


def normalize_summary_stage_hint_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(SummaryStageHint.model_validate(payload))


def normalize_paper_gate_verdict_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(PaperGateVerdict.model_validate(payload))


def normalize_failure_packet_payload(payload: Any) -> dict[str, Any]:
    return model_to_payload(FailurePacket.model_validate(payload))
