from __future__ import annotations

from copy import deepcopy
import hashlib
import hmac
import json
import re
from typing import Any

from pydantic import BaseModel

from core.experiment_artifact_contracts import (
    EXPERIMENT_ARTIFACT_CONTRACT_VERSION,
    list_expected_artifact_filenames,
)
from core.experiment_control_contracts import (
    DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY,
    normalize_paper_entry_policy,
)
from core.domain_context import (
    canonical_domain_context_hash,
    normalize_domain_context_v2,
)
from core.experiment_schema import (
    ClaimPolicyV2,
    EvaluationProtocolRefV2,
    EvidenceLineageFlagsV2,
    EvidenceProvenanceRefV2,
    ExperimentSpec,
    RiskPolicyV2,
    SelectedEvidenceSourceV2,
    model_to_payload,
    normalize_experiment_spec_payload,
    normalize_experiment_spec_v2_comparison_payload,
    normalize_experiment_spec_v2_payload,
    normalize_run_local_task_contract_v2_payload,
)
from core.experiment_stage_contracts import (
    build_stage_contracts,
    normalize_stage_contract_payloads,
    resolve_stage_name,
)
from core.stage_runtime_config import build_stage_runtime_configs


EXPERIMENT_SPEC_SCHEMA_VERSION = "experiment_spec_v1"
EXPERIMENT_SPEC_V2_SCHEMA_VERSION = "experiment_spec_v2"
RUN_LOCAL_TASK_CONTRACT_V2_SCHEMA_VERSION = "run_local_task_contract_v2"
EXPERIMENT_SPEC_V2_COMPARISON_SCHEMA_VERSION = (
    "experiment_spec_v2_comparison_v1"
)
EXPERIMENT_SPEC_HYPOTHESIS_BINDING_SCHEMA_VERSION = (
    "experiment_spec_hypothesis_binding_v1"
)

_SHA256_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
_BLOCKED_REASON_CODES = frozenset(
    {
        "ambiguous_primary_capability",
        "insufficient_structural_evidence",
        "missing_required_asset",
        "missing_access",
        "external_execution_pending",
        "missing_validator_profile",
        "missing_environment",
        "missing_checker",
        "missing_hardware",
    }
)
_UNSUPPORTED_REASON_CODES = frozenset(
    {
        "capability_unsupported",
        "unrepresentable_source_type",
        "unrepresentable_validator_type",
    }
)
_INTERFACE_UNSUPPORTED_REASON_CODES = frozenset(
    {"unrepresentable_source_type", "unrepresentable_validator_type"}
)
_BLOCKED_ALLOWED_CAPABILITY_STATUSES = frozenset(
    {"unresolved", "candidate", "resolved", "frozen"}
)


class ExperimentSpecVersionError(ValueError):
    pass


def build_sandbox_policy() -> dict[str, bool]:
    return {
        "reuse_existing_python": True,
        "allow_pip_install": True,
        "allow_new_uv_env": False,
        "allow_new_conda_env": False,
    }


def _normalize_string_list(value: Any, fallback: list[str]) -> list[str]:
    if not isinstance(value, list):
        return list(fallback)
    normalized = [str(item).strip() for item in value if str(item).strip()]
    return normalized or list(fallback)


def _merge_nested_dicts(base: Any, override: Any) -> Any:
    if not isinstance(base, dict) or not isinstance(override, dict):
        return deepcopy(override)
    merged = deepcopy(base)
    for key, value in override.items():
        if key in merged and isinstance(merged.get(key), dict) and isinstance(value, dict):
            merged[key] = _merge_nested_dicts(merged[key], value)
            continue
        merged[key] = deepcopy(value)
    return merged


def _assert_v1_schema_version(payload: Any, *, label: str) -> None:
    candidate = payload.model_dump(mode="python") if isinstance(payload, BaseModel) else payload
    if not isinstance(candidate, dict) or "schema_version" not in candidate:
        return
    raw_version = candidate.get("schema_version")
    if not isinstance(raw_version, str):
        raise ExperimentSpecVersionError(
            f"{label}.schema_version must be a string when explicitly provided"
        )
    normalized_version = raw_version.strip()
    if normalized_version != EXPERIMENT_SPEC_SCHEMA_VERSION:
        raise ExperimentSpecVersionError(
            f"{label}.schema_version must be {EXPERIMENT_SPEC_SCHEMA_VERSION}; "
            f"received {normalized_version or '<empty>'}"
        )


def _normalize_stage_runtime_configs_with_defaults(
    value: Any,
    *,
    artifact_scope_id: str,
    fallback: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    defaults = build_stage_runtime_configs(
        artifact_scope_id=artifact_scope_id,
    )
    if isinstance(fallback, dict) and fallback:
        defaults = _merge_nested_dicts(defaults, fallback)
    if not isinstance(value, dict) or not value:
        return defaults

    merged = deepcopy(defaults)
    for key, item in value.items():
        normalized_key = str(key).strip()
        if not normalized_key or not isinstance(item, dict):
            continue
        existing = merged.get(normalized_key, {})
        merged[normalized_key] = _merge_nested_dicts(
            existing if isinstance(existing, dict) else {},
            item,
        )
    return merged


def build_experiment_spec(
    *,
    hypothesis: str,
    domain: str,
    user_goal: str,
    current_stage: Any,
    artifact_scope_id: str = "",
    requirements: list[str],
    constraints: list[str],
    dataset_policy: str,
    gpu_mode: str,
    expected_artifacts: list[str] | None = None,
    stage_contracts: dict[str, Any] | None = None,
    resume_context: dict[str, Any] | None = None,
    paper_entry_policy: Any = DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY,
) -> dict[str, Any]:
    normalized_stage = resolve_stage_name(current_stage, "stage1_basic_validation")
    raw_spec = {
        "schema_version": EXPERIMENT_SPEC_SCHEMA_VERSION,
        "hypothesis": str(hypothesis or "").strip(),
        "domain": str(domain or "").strip(),
        "user_goal": str(user_goal or "").strip(),
        "current_stage": normalized_stage,
        "artifact_scope_id": str(artifact_scope_id or "").strip(),
        "resume_context": (
            deepcopy(resume_context) if isinstance(resume_context, dict) else {}
        ),
        "requirements": _normalize_string_list(requirements, []),
        "constraints": _normalize_string_list(constraints, []),
        "dataset_policy": str(dataset_policy or "").strip(),
        "gpu_mode": str(gpu_mode or "off").strip().lower(),
        "sandbox_policy": build_sandbox_policy(),
        "expected_artifacts": _normalize_string_list(
            expected_artifacts,
            list_expected_artifact_filenames(include_optional=True),
        ),
        "stage_contracts": (
            normalize_stage_contract_payloads(stage_contracts)
            if isinstance(stage_contracts, dict) and stage_contracts
            else build_stage_contracts()
        ),
        "stage_runtime_configs": build_stage_runtime_configs(
            artifact_scope_id=str(artifact_scope_id or "").strip(),
        ),
        "artifact_contract_version": EXPERIMENT_ARTIFACT_CONTRACT_VERSION,
        "paper_entry_policy": normalize_paper_entry_policy(paper_entry_policy),
    }
    return normalize_experiment_spec_payload(raw_spec)


def normalize_experiment_spec(
    raw_spec: Any,
    *,
    fallback: dict[str, Any] | None = None,
) -> dict[str, Any]:
    _assert_v1_schema_version(raw_spec, label="experiment_spec")
    _assert_v1_schema_version(fallback, label="experiment_spec_fallback")
    normalized_fallback = (
        deepcopy(fallback)
        if isinstance(fallback, dict)
        else build_experiment_spec(
            hypothesis="",
            domain="unknown",
            user_goal="",
            current_stage="stage1_basic_validation",
            artifact_scope_id="",
            requirements=[],
            constraints=[],
            dataset_policy="ai4s_datasets_then_hf_then_openml_then_uci",
            gpu_mode="off",
        )
    )
    raw = raw_spec if isinstance(raw_spec, dict) else {}
    merged = deepcopy(normalized_fallback)

    merged["schema_version"] = EXPERIMENT_SPEC_SCHEMA_VERSION
    merged["hypothesis"] = str(
        raw.get("hypothesis", merged.get("hypothesis", ""))
        or merged.get("hypothesis", "")
    ).strip()
    merged["domain"] = str(
        raw.get("domain", merged.get("domain", "unknown"))
        or merged.get("domain", "unknown")
    ).strip()
    merged["user_goal"] = str(
        raw.get("user_goal", merged.get("user_goal", ""))
        or merged.get("user_goal", "")
    ).strip()
    merged["current_stage"] = resolve_stage_name(
        raw.get(
            "current_stage",
            merged.get("current_stage", "stage1_basic_validation"),
        ),
        str(
            merged.get("current_stage", "stage1_basic_validation")
            or "stage1_basic_validation"
        ),
    )
    merged["artifact_scope_id"] = str(
        raw.get("artifact_scope_id", merged.get("artifact_scope_id", ""))
        or merged.get("artifact_scope_id", "")
    ).strip()
    merged["resume_context"] = (
        deepcopy(raw.get("resume_context"))
        if isinstance(raw.get("resume_context"), dict)
        else deepcopy(merged.get("resume_context", {}))
    )
    merged["requirements"] = _normalize_string_list(
        raw.get("requirements"),
        list(merged.get("requirements", [])),
    )
    merged["constraints"] = _normalize_string_list(
        raw.get("constraints"),
        list(merged.get("constraints", [])),
    )
    merged["dataset_policy"] = str(
        raw.get("dataset_policy", merged.get("dataset_policy", ""))
        or merged.get("dataset_policy", "")
    ).strip()
    merged["gpu_mode"] = str(
        raw.get("gpu_mode", merged.get("gpu_mode", "off"))
        or merged.get("gpu_mode", "off")
    ).strip().lower()
    if merged["gpu_mode"] not in {"off", "prefer", "require"}:
        merged["gpu_mode"] = str(
            normalized_fallback.get("gpu_mode", "off") or "off"
        ).strip().lower()
    merged["sandbox_policy"] = build_sandbox_policy()
    merged["expected_artifacts"] = _normalize_string_list(
        raw.get("expected_artifacts"),
        list(
            merged.get(
                "expected_artifacts",
                list_expected_artifact_filenames(include_optional=True),
            )
        ),
    )
    stage_contracts = raw.get("stage_contracts")
    if isinstance(stage_contracts, dict) and stage_contracts:
        merged["stage_contracts"] = normalize_stage_contract_payloads(stage_contracts)
    else:
        merged["stage_contracts"] = deepcopy(
            merged.get("stage_contracts", build_stage_contracts())
        )
    stage_runtime_configs = raw.get("stage_runtime_configs")
    merged["stage_runtime_configs"] = _normalize_stage_runtime_configs_with_defaults(
        stage_runtime_configs,
        artifact_scope_id=merged["artifact_scope_id"],
        fallback=(
            merged.get("stage_runtime_configs")
            if isinstance(merged.get("stage_runtime_configs"), dict)
            else None
        ),
    )
    merged["artifact_contract_version"] = EXPERIMENT_ARTIFACT_CONTRACT_VERSION
    merged["paper_entry_policy"] = normalize_paper_entry_policy(
        raw.get(
            "paper_entry_policy",
            merged.get(
                "paper_entry_policy",
                DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY,
            ),
        ),
        fallback=str(
            merged.get(
                "paper_entry_policy",
                DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY,
            )
            or DEFAULT_EXPERIMENT_PAPER_ENTRY_POLICY
        ),
    )
    return normalize_experiment_spec_payload(merged)


def canonical_experiment_payload_hash(payload: Any) -> str:
    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(serialized).hexdigest()


def _hash_payload_without_own_hash(payload: dict[str, Any]) -> str:
    hash_input = deepcopy(payload)
    hash_input.pop("payload_hash", None)
    return canonical_experiment_payload_hash(hash_input)


def _require_sha256(value: Any, *, label: str) -> str:
    normalized = str(value or "").strip()
    if not _SHA256_PATTERN.fullmatch(normalized):
        raise ValueError(f"{label} must use sha256:<64 lowercase hex>")
    return normalized


def _require_nonempty(value: Any, *, label: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{label} must be non-empty")
    return normalized


def _assert_hash_matches(payload: dict[str, Any], *, label: str) -> None:
    actual_hash = _require_sha256(payload.get("payload_hash"), label=f"{label}.payload_hash")
    expected_hash = _hash_payload_without_own_hash(payload)
    if not hmac.compare_digest(actual_hash, expected_hash):
        raise ValueError(f"{label}.payload_hash mismatch")


def _normalize_hashed_model(
    value: Any,
    *,
    model_type: Any,
    label: str,
    required_string_fields: tuple[str, ...],
) -> dict[str, Any]:
    normalized = model_to_payload(model_type.model_validate(value))
    for field_name in required_string_fields:
        _require_nonempty(normalized.get(field_name), label=f"{label}.{field_name}")
    if "source_refs" in normalized and not normalized["source_refs"]:
        raise ValueError(f"{label}.source_refs must be non-empty")
    _assert_hash_matches(normalized, label=label)
    return normalized


def _normalize_selected_evidence_source(value: Any) -> dict[str, Any]:
    normalized = model_to_payload(SelectedEvidenceSourceV2.model_validate(value))
    normalized["provenance"] = _normalize_hashed_model(
        normalized["provenance"],
        model_type=EvidenceProvenanceRefV2,
        label="selected_evidence_source.provenance",
        required_string_fields=(
            "origin_type",
            "origin_id",
            "origin_version",
            "access_policy",
        ),
    )
    normalized["lineage_flags"] = _normalize_hashed_model(
        normalized["lineage_flags"],
        model_type=EvidenceLineageFlagsV2,
        label="selected_evidence_source.lineage_flags",
        required_string_fields=(),
    )
    for field_name in (
        "source_id",
        "evidence_class",
        "role",
        "validator_profile_key",
        "validator_profile_version",
    ):
        _require_nonempty(
            normalized.get(field_name),
            label=f"selected_evidence_source.{field_name}",
        )
    _require_sha256(
        normalized.get("source_payload_hash"),
        label="selected_evidence_source.source_payload_hash",
    )
    if not normalized["source_refs"]:
        raise ValueError("selected_evidence_source.source_refs must be non-empty")
    _assert_hash_matches(normalized, label="selected_evidence_source")
    return normalized


def build_experiment_hypothesis_binding_hash(hypothesis: Any) -> str:
    if not isinstance(hypothesis, str):
        raise ValueError("hypothesis binding requires a string")
    normalized_hypothesis = hypothesis.strip()
    return canonical_experiment_payload_hash(
        {
            "schema_version": EXPERIMENT_SPEC_HYPOTHESIS_BINDING_SCHEMA_VERSION,
            "hypothesis": normalized_hypothesis,
        }
    )


def _normalize_run_local_task_contract_v2(
    payload: Any,
    *,
    verify_payload_hash: bool,
) -> dict[str, Any]:
    candidate = deepcopy(payload) if isinstance(payload, dict) else payload
    if isinstance(candidate, dict) and not candidate.get("payload_hash"):
        candidate["payload_hash"] = "pending"
    normalized = normalize_run_local_task_contract_v2_payload(candidate)

    normalized["evaluation_protocol"] = _normalize_hashed_model(
        normalized["evaluation_protocol"],
        model_type=EvaluationProtocolRefV2,
        label="run_local_task_contract.evaluation_protocol",
        required_string_fields=("protocol_key", "protocol_version"),
    )
    normalized["risk_policy"] = _normalize_hashed_model(
        normalized["risk_policy"],
        model_type=RiskPolicyV2,
        label="run_local_task_contract.risk_policy",
        required_string_fields=("policy_key", "policy_version"),
    )
    normalized["claim_policy"] = _normalize_hashed_model(
        normalized["claim_policy"],
        model_type=ClaimPolicyV2,
        label="run_local_task_contract.claim_policy",
        required_string_fields=("policy_version",),
    )

    selected_sources = [
        _normalize_selected_evidence_source(item)
        for item in normalized["selected_evidence_sources"]
    ]
    selected_sources.sort(key=lambda item: (item["role"], item["source_id"]))
    selected_identities = [
        (item["role"], item["source_id"]) for item in selected_sources
    ]
    if len(selected_identities) != len(set(selected_identities)):
        raise ValueError("selected_evidence_sources contain duplicate role/source_id")
    normalized["selected_evidence_sources"] = selected_sources

    requested_targets = sorted(
        normalized["requested_validation_targets"],
        key=lambda item: item["target_id"],
    )
    target_ids = [item["target_id"] for item in requested_targets]
    if len(target_ids) != len(set(target_ids)):
        raise ValueError("requested_validation_targets contain duplicate target_id")
    for index, item in enumerate(requested_targets):
        for field_name in ("target_id", "target_type", "description"):
            _require_nonempty(
                item.get(field_name),
                label=f"requested_validation_targets[{index}].{field_name}",
            )
        if not item["source_refs"]:
            raise ValueError(
                f"requested_validation_targets[{index}].source_refs must be non-empty"
            )
    normalized["requested_validation_targets"] = requested_targets

    external_requirements = sorted(
        normalized["external_validation_requirements"],
        key=lambda item: item["requirement_id"],
    )
    requirement_ids = [item["requirement_id"] for item in external_requirements]
    if len(requirement_ids) != len(set(requirement_ids)):
        raise ValueError(
            "external_validation_requirements contain duplicate requirement_id"
        )
    for index, item in enumerate(external_requirements):
        for field_name in ("requirement_id", "requirement_type", "description"):
            _require_nonempty(
                item.get(field_name),
                label=f"external_validation_requirements[{index}].{field_name}",
            )
        if not item["source_refs"]:
            raise ValueError(
                f"external_validation_requirements[{index}].source_refs must be non-empty"
            )
    normalized["external_validation_requirements"] = external_requirements

    for field_name in (
        "task_descriptor",
        "routing_identity_hash",
        "capability_resolution_hash",
        "hypothesis_hash",
        "execution_mode",
    ):
        _require_nonempty(
            normalized.get(field_name),
            label=f"run_local_task_contract.{field_name}",
        )
    for field_name in (
        "routing_identity_hash",
        "capability_resolution_hash",
        "hypothesis_hash",
    ):
        _require_sha256(
            normalized.get(field_name),
            label=f"run_local_task_contract.{field_name}",
        )
    if not normalized["source_refs"]:
        raise ValueError("run_local_task_contract.source_refs must be non-empty")

    allowed_evidence_classes = set(normalized["allowed_evidence_classes"])
    selected_evidence_classes = {
        item["evidence_class"] for item in normalized["selected_evidence_sources"]
    }
    if not selected_evidence_classes.issubset(allowed_evidence_classes):
        raise ValueError(
            "selected_evidence_sources contain evidence classes outside "
            "allowed_evidence_classes"
        )

    primary_capability_key = normalized.get("primary_capability_key")
    if primary_capability_key == "":
        raise ValueError("run_local_task_contract.primary_capability_key cannot be empty")
    if primary_capability_key in normalized["auxiliary_capability_keys"]:
        raise ValueError("primary capability cannot also be auxiliary")

    status = normalized["status"]
    reason_codes = set(normalized["status_reason_codes"])
    if status == "ready":
        if reason_codes or not primary_capability_key:
            raise ValueError("ready contract requires primary capability and no reasons")
        if not normalized["allowed_evidence_classes"]:
            raise ValueError("ready contract requires allowed evidence classes")
        if not normalized["selected_evidence_sources"]:
            raise ValueError("ready contract requires selected evidence sources")
        if not normalized["requested_validation_targets"]:
            raise ValueError("ready contract requires validation targets")
        if not normalized["claim_policy"]["maximum_permitted_claim_types"]:
            raise ValueError("ready contract requires a non-empty claim policy")
    elif status == "blocked":
        if not reason_codes or not reason_codes.issubset(_BLOCKED_REASON_CODES):
            raise ValueError("blocked contract has invalid status_reason_codes")
    else:
        if not reason_codes or not reason_codes.issubset(_UNSUPPORTED_REASON_CODES):
            raise ValueError("unsupported contract has invalid status_reason_codes")
        if "capability_unsupported" in reason_codes and primary_capability_key:
            raise ValueError(
                "capability_unsupported contract cannot claim a primary capability"
            )

    normalized["payload_hash"] = _hash_payload_without_own_hash(normalized)
    if verify_payload_hash:
        supplied_hash = _require_sha256(
            payload.get("payload_hash") if isinstance(payload, dict) else None,
            label="run_local_task_contract.payload_hash",
        )
        if not hmac.compare_digest(supplied_hash, normalized["payload_hash"]):
            raise ValueError("run_local_task_contract.payload_hash mismatch")
    return normalize_run_local_task_contract_v2_payload(normalized)


def build_run_local_task_contract_v2(
    *,
    status: str,
    status_reason_codes: list[str],
    task_descriptor: str,
    routing_identity_hash: str,
    capability_resolution_hash: str,
    hypothesis: str,
    primary_capability_key: str | None,
    auxiliary_capability_keys: list[str],
    execution_mode: str,
    evaluation_protocol: dict[str, Any],
    risk_policy: dict[str, Any],
    allowed_evidence_classes: list[str],
    selected_evidence_sources: list[dict[str, Any]],
    requested_validation_targets: list[dict[str, Any]],
    claim_policy: dict[str, Any],
    external_execution_required: bool,
    external_validation_requirements: list[dict[str, Any]],
    source_refs: list[str],
) -> dict[str, Any]:
    raw_contract = {
        "schema_version": RUN_LOCAL_TASK_CONTRACT_V2_SCHEMA_VERSION,
        "status": status,
        "status_reason_codes": deepcopy(status_reason_codes),
        "task_descriptor": task_descriptor,
        "routing_identity_hash": routing_identity_hash,
        "capability_resolution_hash": capability_resolution_hash,
        "hypothesis_hash": build_experiment_hypothesis_binding_hash(hypothesis),
        "primary_capability_key": primary_capability_key,
        "auxiliary_capability_keys": deepcopy(auxiliary_capability_keys),
        "execution_mode": execution_mode,
        "evaluation_protocol": deepcopy(evaluation_protocol),
        "risk_policy": deepcopy(risk_policy),
        "allowed_evidence_classes": deepcopy(allowed_evidence_classes),
        "selected_evidence_sources": deepcopy(selected_evidence_sources),
        "requested_validation_targets": deepcopy(requested_validation_targets),
        "claim_policy": deepcopy(claim_policy),
        "external_execution_required": external_execution_required,
        "external_validation_requirements": deepcopy(
            external_validation_requirements
        ),
        "source_refs": deepcopy(source_refs),
        "payload_hash": "",
    }
    return _normalize_run_local_task_contract_v2(
        raw_contract,
        verify_payload_hash=False,
    )


def normalize_run_local_task_contract_v2(payload: Any) -> dict[str, Any]:
    return _normalize_run_local_task_contract_v2(
        payload,
        verify_payload_hash=True,
    )


def _validate_contract_capability_status_matrix(
    *,
    contract_status: str,
    status_reason_codes: list[str],
    contract_primary_capability_key: str | None,
    capability_status: str,
) -> None:
    """Validate the generic status relation without owning capability state.

    A2b owns the relation contract; A2c owns the capability state schema and
    transition writer.  Keeping this helper scalar-only lets A2c reuse the
    matrix without introducing a second capability model here.
    """

    reasons = set(status_reason_codes)
    if contract_status == "ready":
        if capability_status != "frozen" or not contract_primary_capability_key:
            raise ValueError(
                "ready contract requires frozen capability resolution with primary"
            )
        if reasons:
            raise ValueError("ready contract cannot carry status reasons")
        return

    if contract_status == "blocked":
        if capability_status not in _BLOCKED_ALLOWED_CAPABILITY_STATUSES:
            raise ValueError(
                "blocked contract requires an allowed non-unsupported capability status"
            )
        return

    if contract_status != "unsupported":
        raise ValueError("unknown run-local contract status")

    if capability_status == "unsupported":
        if contract_primary_capability_key is not None:
            raise ValueError(
                "terminal unsupported capability cannot retain a primary capability"
            )
        if "capability_unsupported" not in reasons:
            raise ValueError(
                "terminal unsupported capability requires capability_unsupported"
            )
        if reasons & _INTERFACE_UNSUPPORTED_REASON_CODES:
            raise ValueError(
                "terminal capability and contract interface reasons cannot be mixed"
            )
        return

    if capability_status == "frozen":
        if not contract_primary_capability_key:
            raise ValueError(
                "frozen interface-unsupported contract requires a primary capability"
            )
        if "capability_unsupported" in reasons or not (
            reasons & _INTERFACE_UNSUPPORTED_REASON_CODES
        ):
            raise ValueError(
                "frozen unsupported contract requires only interface-gap reasons"
            )
        return

    raise ValueError(
        "unsupported contract requires terminal capability or frozen interface gap"
    )


def _normalize_domain_context_binding(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("domain_context binding must be an object")
    snapshot = normalize_domain_context_v2(value.get("snapshot"))
    if snapshot.get("host_validation_projection") is not None:
        raise ValueError("pre-run domain context cannot contain host validation projection")
    expected_context_hash = canonical_domain_context_hash(snapshot)
    actual_context_hash = _require_sha256(
        value.get("context_hash"),
        label="domain_context.context_hash",
    )
    if not hmac.compare_digest(actual_context_hash, expected_context_hash):
        raise ValueError("domain_context.context_hash mismatch")
    return {
        "schema_version": "domain_context_binding_v1",
        "context_schema_version": snapshot["schema_version"],
        "context_hash": expected_context_hash,
        "snapshot": snapshot,
    }


def normalize_experiment_spec_v2(payload: Any) -> dict[str, Any]:
    normalized = normalize_experiment_spec_v2_payload(payload)
    _require_nonempty(normalized.get("hypothesis"), label="experiment_spec_v2.hypothesis")
    _require_nonempty(normalized.get("domain"), label="experiment_spec_v2.domain")
    normalized["domain_context"] = _normalize_domain_context_binding(
        normalized["domain_context"]
    )
    normalized["run_local_task_contract"] = normalize_run_local_task_contract_v2(
        normalized["run_local_task_contract"]
    )

    snapshot = normalized["domain_context"]["snapshot"]
    contract = normalized["run_local_task_contract"]
    routing_identity = snapshot["routing_identity"]
    capability_resolution = snapshot["capability_resolution"]
    expected_bindings = {
        "routing_identity_hash": routing_identity["identity_hash"],
        "capability_resolution_hash": capability_resolution["payload_hash"],
        "hypothesis_hash": build_experiment_hypothesis_binding_hash(
            normalized["hypothesis"]
        ),
    }
    for field_name, expected_value in expected_bindings.items():
        if not hmac.compare_digest(contract[field_name], expected_value):
            raise ValueError(f"run_local_task_contract.{field_name} mismatch")

    capability_status = capability_resolution["status"]
    context_primary = capability_resolution["primary_capability_key"]
    context_auxiliary = capability_resolution["auxiliary_capability_keys"]
    contract_primary = contract["primary_capability_key"]
    contract_auxiliary = contract["auxiliary_capability_keys"]
    if contract_primary != context_primary or contract_auxiliary != context_auxiliary:
        raise ValueError("run_local_task_contract capability composition mismatch")
    _validate_contract_capability_status_matrix(
        contract_status=contract["status"],
        status_reason_codes=contract["status_reason_codes"],
        contract_primary_capability_key=contract_primary,
        capability_status=capability_status,
    )
    return normalize_experiment_spec_v2_payload(normalized)


def migrate_experiment_spec_v1_to_v2(
    raw_v1: Any,
    *,
    domain_context: dict[str, Any],
    run_local_task_contract: dict[str, Any],
) -> dict[str, Any]:
    normalized_v1 = normalize_experiment_spec(raw_v1)
    normalized_context = normalize_domain_context_v2(domain_context)
    normalized_contract = normalize_run_local_task_contract_v2(
        run_local_task_contract
    )
    legacy_domain = str(
        normalized_context.get("legacy_projection", {}).get("domain_key", "")
        or ""
    ).strip()
    if legacy_domain and normalized_v1["domain"] != legacy_domain:
        raise ValueError("experiment_spec_v1 domain conflicts with legacy projection")
    context_hash = canonical_domain_context_hash(normalized_context)
    raw_v2 = deepcopy(normalized_v1)
    raw_v2["schema_version"] = EXPERIMENT_SPEC_V2_SCHEMA_VERSION
    raw_v2["domain_context"] = {
        "schema_version": "domain_context_binding_v1",
        "context_schema_version": normalized_context["schema_version"],
        "context_hash": context_hash,
        "snapshot": normalized_context,
    }
    raw_v2["run_local_task_contract"] = normalized_contract
    return normalize_experiment_spec_v2(raw_v2)


def project_experiment_spec_v2_to_v1(payload: Any) -> dict[str, Any]:
    normalized_v2 = normalize_experiment_spec_v2(payload)
    projected = {
        key: deepcopy(normalized_v2[key])
        for key in ExperimentSpec.model_fields
    }
    projected["schema_version"] = EXPERIMENT_SPEC_SCHEMA_VERSION
    return normalize_experiment_spec_payload(projected)


def _collect_difference_paths(left: Any, right: Any, *, prefix: str = "") -> list[str]:
    if isinstance(left, dict) and isinstance(right, dict):
        paths: list[str] = []
        for key in sorted(set(left) | set(right)):
            child_prefix = f"{prefix}.{key}" if prefix else str(key)
            if key not in left or key not in right:
                paths.append(child_prefix)
                continue
            paths.extend(
                _collect_difference_paths(
                    left[key],
                    right[key],
                    prefix=child_prefix,
                )
            )
        return paths
    if isinstance(left, list) and isinstance(right, list):
        if left == right:
            return []
        return [prefix]
    return [] if left == right else [prefix]


def _finalize_experiment_spec_v2_comparison(
    payload: dict[str, Any],
) -> dict[str, Any]:
    candidate = deepcopy(payload)
    candidate["payload_hash"] = "pending"
    normalized = normalize_experiment_spec_v2_comparison_payload(candidate)
    normalized["payload_hash"] = _hash_payload_without_own_hash(normalized)
    return normalize_experiment_spec_v2_comparison_payload(normalized)


def build_experiment_spec_v2_comparison(
    live_v1: Any,
    experiment_spec_v2: Any,
) -> dict[str, Any]:
    normalized_v1 = normalize_experiment_spec(live_v1)
    v1_hash = canonical_experiment_payload_hash(normalized_v1)
    try:
        normalized_v2 = normalize_experiment_spec_v2(experiment_spec_v2)
    except (TypeError, ValueError) as exc:
        return _finalize_experiment_spec_v2_comparison(
            {
                "schema_version": EXPERIMENT_SPEC_V2_COMPARISON_SCHEMA_VERSION,
                "comparison_status": "invalid_v2",
                "v1_hash": v1_hash,
                "v2_hash": None,
                "projected_v1_hash": None,
                "projection_equal": None,
                "difference_paths": [],
                "error_codes": [f"invalid_v2:{exc.__class__.__name__}"],
            }
        )

    projected_v1 = project_experiment_spec_v2_to_v1(normalized_v2)
    v2_hash = canonical_experiment_payload_hash(normalized_v2)
    projected_v1_hash = canonical_experiment_payload_hash(projected_v1)
    projection_equal = hmac.compare_digest(v1_hash, projected_v1_hash)
    difference_paths = _collect_difference_paths(normalized_v1, projected_v1)
    return _finalize_experiment_spec_v2_comparison(
        {
            "schema_version": EXPERIMENT_SPEC_V2_COMPARISON_SCHEMA_VERSION,
            "comparison_status": (
                "equivalent_projection"
                if projection_equal
                else "projection_mismatch"
            ),
            "v1_hash": v1_hash,
            "v2_hash": v2_hash,
            "projected_v1_hash": projected_v1_hash,
            "projection_equal": projection_equal,
            "difference_paths": difference_paths,
            "error_codes": [],
        }
    )


def normalize_experiment_spec_v2_comparison(
    payload: Any,
    *,
    live_v1: Any,
    experiment_spec_v2: Any,
) -> dict[str, Any]:
    normalized = normalize_experiment_spec_v2_comparison_payload(payload)
    _assert_hash_matches(normalized, label="experiment_spec_v2_comparison")
    expected = build_experiment_spec_v2_comparison(live_v1, experiment_spec_v2)
    if normalized != expected:
        raise ValueError("experiment_spec_v2_comparison derived fields mismatch")
    return normalized


__all__ = [
    "EXPERIMENT_SPEC_SCHEMA_VERSION",
    "EXPERIMENT_SPEC_V2_COMPARISON_SCHEMA_VERSION",
    "EXPERIMENT_SPEC_V2_SCHEMA_VERSION",
    "RUN_LOCAL_TASK_CONTRACT_V2_SCHEMA_VERSION",
    "ExperimentSpecVersionError",
    "build_experiment_hypothesis_binding_hash",
    "build_experiment_spec_v2_comparison",
    "build_experiment_spec",
    "build_run_local_task_contract_v2",
    "build_sandbox_policy",
    "canonical_experiment_payload_hash",
    "migrate_experiment_spec_v1_to_v2",
    "normalize_experiment_spec",
    "normalize_experiment_spec_v2",
    "normalize_experiment_spec_v2_comparison",
    "normalize_run_local_task_contract_v2",
    "project_experiment_spec_v2_to_v1",
]
